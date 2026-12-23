import { $, plural, post, toast } from "/static/dom.js";
import { liveList } from "/static/list.js";
import { onScreen } from "/static/screens.js";

const REFRESH_MS = 10000;
const ACTIONS = [["code", "VS Code"], ["terminal", "Terminal"], ["claude", "Claude"], ["folder", "Folder"]];

let list;
let isLoading = false;

async function run(button, name, action) {
  button.disabled = true; // A double tap must not open two windows.
  const result = await post(`/api/projects/${encodeURIComponent(name)}/${action}`);
  button.disabled = false;
  if (result) toast(result.message);
}

function describe({ branch, changes, ahead, python }) {
  const parts = []; // Counts first, so a long branch name cannot push them out.
  if (changes) parts.push(plural(changes, "change"));
  if (ahead) parts.push(`${ahead} unpushed`);
  parts.push(branch || "no git");
  if (python) parts.push(`Python ${python}`);
  return parts.join(" · ");
}

async function load() {
  if (isLoading || document.hidden) return; // Do not pile up requests on a slow repository.
  isLoading = true;
  try {
    const response = await fetch("/api/projects");
    if (!response.ok) throw new Error(response.status);
    const { items } = await response.json();
    list.show(
      items.map((item) => ({
        title: item.name,
        detail: describe(item),
        tone: item.changes || item.ahead ? "warn" : "good",
        badge: item.claude ? "Claude running" : "",
        actions: ACTIONS.map(([action, label]) => ({
          label,
          isQuiet: action !== "code",
          run: (button) => run(button, item.name, action),
        })),
      })),
    );
  } catch (error) {
    list.message("Could not read the projects. Trying again.");
  } finally {
    isLoading = false;
  }
}

export function startProjects() {
  list = liveList($("#development"), {
    empty: "No projects selected. On the computer, run: uv run streamduck projects",
  });
  list.message("Reading projects.");
  onScreen("development", () => {
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => clearInterval(timer);
  });
}
