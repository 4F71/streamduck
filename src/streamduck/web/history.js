import { $, post, setText } from "/static/dom.js";
import { clockTime, liveList } from "/static/list.js";
import { onScreen, openScreen } from "/static/screens.js";

const REFRESH_MS = 10000;
const TONES = { info: "good", warning: "warn", critical: "bad" };
const NAMES = { app: "Programs", git: "Git", docker: "Docker", command: "Commands" };

let activityList;
let noticeList;

async function loadActivity() {
  try {
    const response = await fetch("/api/activity");
    if (!response.ok) throw new Error(response.status);
    const { items } = await response.json();
    activityList.show(
      items.map((item) => ({
        kind: item.category,
        title: item.title,
        detail: item.detail,
        badge: NAMES[item.category],
        tone: item.ok ? "good" : "bad",
        time: clockTime(item.time),
      })),
    );
  } catch (error) {
    activityList.message("Could not read the history. Trying again.");
  }
}

const openTarget = (target) => (target ? () => openScreen(target) : null);

export function showNotices(data) {
  if (data.state === "error") return;
  const badge = $("#unread");
  badge.hidden = data.unread === 0;
  setText("#unread", String(data.unread));
  noticeList.show(
    data.items.map((item) => ({
      kind: item.level,
      title: item.title,
      detail: item.detail,
      tone: TONES[item.level],
      badge: item.read ? "" : "New",
      time: clockTime(item.time),
      open: openTarget(item.target),
    })),
  );
}

export function startHistory() {
  activityList = liveList($("#activity"), {
    filters: [["", "All"], ...Object.entries(NAMES)],
    empty: "No activity yet",
  });
  noticeList = liveList($("#notices"), {
    filters: [["", "All"], ["critical", "Critical"], ["warning", "Warning"], ["info", "Info"]],
    empty: "No alerts. Watching RAM, disk, Docker and GitHub.",
  });
  onScreen("activity", () => {
    loadActivity();
    const timer = setInterval(loadActivity, REFRESH_MS);
    return () => clearInterval(timer);
  });
  onScreen("notices", () => () => {
    post("/api/notices/read");
  });
  $("#clear-notices").addEventListener("click", () => post("/api/notices/clear"));
}
