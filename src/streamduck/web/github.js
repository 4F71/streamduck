import { ask } from "/static/dialog.js";
import { $, plural, post, toast } from "/static/dom.js";
import { showStats } from "/static/contributions.js";
import { ago, element, liveList } from "/static/list.js";
import { postWithPin } from "/static/pin.js";
import { closeScreen, onScreen, openScreen } from "/static/screens.js";

const REFRESH_MS = 30000;
const CHECKS = { SUCCESS: "good", FAILURE: "bad", ERROR: "bad", PENDING: "busy-run", EXPECTED: "busy-run" };
const RESULTS = { success: "good", failure: "bad", timed_out: "bad", startup_failure: "bad" };
const RESULT_NAMES = {
  success: "Passed", failure: "Failed", cancelled: "Cancelled", skipped: "Skipped", timed_out: "Timed out",
  in_progress: "Running", queued: "Queued", waiting: "Waiting",
};
const TABS = [
  ["git", "Git"], ["commit", "Commit"], ["branch", "Branch"],
  ["issue", "Issue"], ["pull", "PR"], ["run", "Actions"],
];

let repositories = [];
let repositoryList;
let detailList;
let current = null; // { id, name, local }
let detail = null;
let git = null;
let tab = "commit";

const since = (iso) => (iso ? ago(Date.parse(iso) / 1000) : "");

export function showGithub(data) {
  if (data.state !== "ready") {
    if (!repositories.length) repositoryList.message(data.message || "Could not read GitHub");
    return;
  }
  repositories = data.repositories;
  showStats(data.stats);
  repositoryList.show([...repositories.flatMap(todoItems), ...repositories.map(repositoryItem)]);
}

function repositoryItem(item) {
  const counts = [item.pulls && plural(item.pulls, "PR"), item.issues && plural(item.issues, "issue")];
  return {
    kind: ["repo", item.local ? "local" : "remote"],
    title: item.name,
    detail: item.commit || item.description,
    tone: CHECKS[item.check] || "",
    badge: counts.filter(Boolean).join(" · "),
    time: since(item.pushed),
    open: () => openRepository(item),
  };
}

/** What needs attention: failed Actions, open PRs and pending local work. */
function todoItems(item) {
  const todo = (title, detail, tone, badge, tabName) => ({
    kind: "todo", title, detail, tone, badge, open: () => openRepository(item, tabName),
  });
  const local = [
    item.changes && plural(item.changes, "change"),
    item.ahead && plural(item.ahead, "unpushed commit"),
  ].filter(Boolean);
  return [
    ...(CHECKS[item.check] === "bad" ? [todo(item.name, item.commit, "bad", "Actions failed", "run")] : []),
    ...item.openPulls.map((pull) =>
      todo(`#${pull.number} ${pull.title}`, item.name, "busy-run", pull.draft ? "Draft PR" : "Open PR", "pull")),
    ...(local.length
      ? [todo(item.name, `${local.join(", ")} · ${item.branch}`, "warn", item.changes ? "To commit" : "To push", "git")]
      : []),
  ];
}

function openRepository(item, tabName) {
  current = item;
  detail = null;
  git = null;
  $("#repo-name").textContent = item.name;
  detailList.message("Loading");
  detailList.filter(tabName || (item.local ? "git" : "commit"));
  openScreen("repo");
}

async function fetchJson(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

async function load() {
  const { id, local } = current;
  try {
    const [nextDetail, nextGit] = await Promise.all([
      fetchJson(`/api/github/${id}`),
      local ? fetchJson(`/api/git/${id}`) : null,
    ]);
    if (current.id !== id) return; // Another repository was opened meanwhile.
    detail = nextDetail;
    git = nextGit;
    draw();
  } catch (error) {
    if (!detail && current.id === id) detailList.message(error.message || "Could not read the repository");
  }
}

async function run(path, body, button) {
  if (button) button.disabled = true;
  const result = await postWithPin(path, body);
  if (button) button.disabled = false;
  if (result) toast(result.message);
  await load();
}

const remote = (action, body, button) => run(`/api/github/${current.id}/${action}`, body, button);
const local = (action, body, button) => run(`/api/git/${current.id}/${action}`, body, button);
const openPage = (page) => () => post(`/api/github/${current.id}/open`, { page }).then((r) => r && toast(r.message));

async function confirmThen(question, action) {
  if (await ask(question)) await action();
}

function gitItems() {
  if (!git) return [];
  return git.files.map((file) => ({
    kind: "git",
    title: file.path.split("/").pop() || file.path,
    detail: file.path,
    tone: file.conflict ? "bad" : file.staged ? "good" : "warn",
    badge: file.conflict ? "Conflict" : file.secret ? "Secret" : file.staged ? "Staged" : file.new ? "New" : "Changed",
    actions: file.conflict || (file.secret && !file.staged) ? [] : [
      file.staged
        ? { label: "Unstage", isQuiet: true, run: (button) => local("unstage", { path: file.path }, button) }
        : { label: "Stage", run: (button) => local("stage", { path: file.path }, button) },
    ],
  }));
}

function branchItems() {
  const names = new Set(detail.branches.map((item) => item.name));
  const localOnly = git ? git.branches.filter((name) => !names.has(name)) : [];
  const all = [...detail.branches, ...localOnly.map((name) => ({ name, title: "Only on this computer" }))];
  return all.map((item) => {
    const isCurrent = git && git.branch === item.name;
    return {
      kind: "branch",
      title: item.name,
      detail: item.title,
      tone: isCurrent ? "good" : "",
      badge: isCurrent ? "Current" : item.name === detail.default ? "Default" : "",
      time: since(item.time),
      actions: git && !isCurrent
        ? [{ label: "Switch", isQuiet: true, run: (button) => local("switch", { branch: item.name }, button) }]
        : [],
    };
  });
}

function pullItems() {
  return detail.pulls.map((item) => {
    const name = `#${item.number} ${item.title}`;
    const canMerge = item.mergeable === "MERGEABLE" && !item.draft;
    const merge = (button) =>
      confirmThen(
        { title: `Merge PR #${item.number}?`, text: `${item.title} (${item.head} → ${item.base})`, confirm: "Merge" },
        () => remote("merge", { number: item.number }, button),
      );
    const close = (button) =>
      confirmThen(
        { title: `Close PR #${item.number}?`, text: "It will be closed without merging.", confirm: "Close" },
        () => remote("close", { number: item.number }, button),
      );
    return {
      kind: "pull",
      title: name,
      detail: `${item.head} → ${item.base}`,
      tone: CHECKS[item.check] || "",
      badge: item.draft ? "Draft" : item.mergeable === "CONFLICTING" ? "Conflict" : "",
      open: openPage(`pull/${item.number}`),
      actions: [
        { label: "Close", isQuiet: true, run: close },
        ...(canMerge ? [{ label: "Merge", run: merge }] : []),
      ],
    };
  });
}

function draw() {
  if (!detail) return;
  detailList.show([
    ...gitItems(),
    ...detail.commits.map((item) => ({
      kind: "commit", title: item.title, detail: `${item.sha.slice(0, 7)} · ${item.author}`,
      tone: CHECKS[item.check] || "", time: since(item.time), open: openPage(`commit/${item.sha}`),
    })),
    ...branchItems(),
    ...detail.issues.map((item) => ({
      kind: "issue", title: `#${item.number} ${item.title}`, detail: item.author, tone: "good",
      time: since(item.time), open: openPage(`issues/${item.number}`),
    })),
    ...pullItems(),
    ...detail.runs.map((item) => ({
      kind: "run", title: item.title, detail: `${item.name} · ${item.branch}`,
      tone: item.conclusion ? RESULTS[item.conclusion] || "" : "busy-run",
      badge: RESULT_NAMES[item.conclusion || item.status] || item.conclusion || item.status,
      time: since(item.time), open: openPage(`actions/runs/${item.id}`),
    })),
  ]);
  drawTools();
}

function tool(label, action, isQuiet) {
  const button = element("button", isQuiet ? "action quiet" : "action", label);
  button.addEventListener("click", () => action(button));
  return button;
}

function gitTools() {
  const commit = async (button) => {
    const count = git.files.filter((file) => file.staged).length;
    const answer = await ask({
      title: `Commit ${plural(count, "file")}?`, text: `Branch: ${git.branch}`, confirm: "Commit",
      fields: [{ name: "message", label: "Commit message" }],
    });
    if (answer) await local("commit", answer, button);
  };
  const push = (button) =>
    confirmThen(
      { title: "Push to GitHub?", text: `${current.name}: ${git.branch}`, confirm: "Push" },
      () => local("push", {}, button),
    );
  const ahead = git.upstream ? git.ahead : "new";
  return [
    tool("Stage all", (button) => local("stage", {}, button), true),
    tool("Commit", commit),
    tool(git.behind ? `Pull (${git.behind})` : "Pull", (button) => local("pull", {}, button), true),
    tool(ahead ? `Push (${ahead})` : "Push", push),
  ];
}

function drawTools() {
  const box = $("#repo-tools");
  box.textContent = "";
  const info = $("#repo-branch");
  info.textContent = git ? git.branch : detail ? detail.default : "";
  if (!detail) return;
  if (tab === "git" && git) box.append(...gitTools());
  if (tab === "issue") {
    box.append(tool("New issue", async (button) => {
      const answer = await ask({
        title: "New issue", confirm: "Create",
        fields: [{ name: "title", label: "Title" }, { name: "body", label: "Description", isLong: true }],
      });
      if (answer) await remote("issue", answer, button);
    }));
  }
  if (tab === "branch") {
    box.append(tool("New branch", async (button) => {
      const answer = await ask({
        title: "New branch", text: `Created on GitHub from ${detail.default}.`, confirm: "Create",
        fields: [{ name: "name", label: "Branch name" }],
      });
      if (answer) await remote("branch", answer, button);
    }));
  }
  box.hidden = !box.children.length;
}

const EMPTY = {
  git: () => (current && current.local ? "Working tree is clean" : "This repository is not on the computer"),
  issue: () => "No open issues", pull: () => "No open PRs", run: () => "No Actions runs",
};

export function startGithub() {
  repositoryList = liveList($("#github"), {
    filters: [["stats", "Contributions"], ["todo", "To do"], ["repo", "Repositories"], ["local", "On this computer"], ["remote", "Only on GitHub"]],
    empty: "Nothing here",
    onFilter: (kind) => {
      $("#stats").hidden = kind !== "stats";
    },
  });
  repositoryList.filter("stats");
  // Search works on the repository list, so typing switches to it.
  $("#repo-search").addEventListener("input", ({ target }) => {
    const isList = $("#github .chip.on[data-kind=stats], #github .chip.on[data-kind=todo]") === null;
    if (target.value && !isList) $("#github .chip[data-kind=repo]").click();
  });
  repositoryList.message("Loading");
  detailList = liveList($("#repo"), {
    filters: TABS,
    empty: () => (EMPTY[tab] ? EMPTY[tab]() : "Nothing here"),
    onFilter: (kind) => {
      tab = kind;
      drawTools();
    },
  });
  $("#repo-back").addEventListener("click", () => {
    closeScreen("repo");
    openScreen("github");
  });
  onScreen("repo", () => {
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => clearInterval(timer);
  });
}
