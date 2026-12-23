import { $, $$, post, toast } from "/static/dom.js";
import { moveGlow, pulseGlow } from "/static/glow.js";
import { showMedia, startMedia } from "/static/media.js";
import { startClock, syncTime } from "/static/clock.js";
import { showGithub, startGithub } from "/static/github.js";
import { showNotices, startHistory } from "/static/history.js";
import { loadLayout, startLayout } from "/static/layout.js";
import { startLyrics } from "/static/lyrics.js";
import { startPairing } from "/static/pairing.js";
import { startProjects } from "/static/projects.js";
import { startScreens } from "/static/screens.js";
import { startWords } from "/static/words.js";
import { showExtras, showSystem } from "/static/system.js";

const STAGE = { width: 693, height: 320 };
// The server sends something at least every 5 s; two missed messages mean the link is dead.
const STALE_AFTER_MS = 12000;
const RETRY_MS = 2000;
const DONE_MS = 1200;

let source = null;
let staleTimer;
let retryTimer;

function fit() {
  const scale = Math.min(innerWidth / STAGE.width, innerHeight / STAGE.height);
  $("#stage").style.transform = `translate(-50%, -50%) scale(${scale})`;
}

function showOffline(isOffline) {
  $("#offline").hidden = !isOffline;
}

function disconnect() {
  clearTimeout(staleTimer);
  clearTimeout(retryTimer);
  if (source) source.close();
  source = null;
}

function lose() {
  disconnect();
  if (document.hidden) return; // Reconnects when the page is visible again.
  $("#offline-title").textContent = "Connection lost";
  $("#offline-text").textContent = "Trying again. Check the USB cable and the computer.";
  showOffline(true);
  moveGlow(false); // The first media event after reconnecting restarts it.
  retryTimer = setTimeout(connect, RETRY_MS);
}

function keepAlive() {
  showOffline(false);
  clearTimeout(staleTimer);
  staleTimer = setTimeout(lose, STALE_AFTER_MS);
}

function listen() {
  disconnect(); // Two connection attempts may have finished at once.
  loadLayout();
  syncTime();
  source = new EventSource("/events");
  staleTimer = setTimeout(lose, STALE_AFTER_MS);
  const handlers = {
    system: showSystem, extras: showExtras, media: showMedia, apps: showApps,
    notices: showNotices, beat: pulseGlow,
    github: showGithub, heartbeat() {},
  };
  for (const [name, handle] of Object.entries(handlers)) {
    source.addEventListener(name, (event) => {
      keepAlive();
      handle(JSON.parse(event.data));
    });
  }
  source.addEventListener("error", lose, { once: true });
}

async function connect() {
  disconnect();
  let status;
  try {
    status = (await fetch("/api/session")).status;
  } catch (error) {
    lose();
    return;
  }
  if (document.hidden) return;
  $("#pairing").hidden = status !== 401;
  if (status === 401) showOffline(false);
  else if (status === 200) listen();
  else lose();
}

/** Marks the tiles of running programs. */
function showApps({ running = [] }) {
  for (const button of $$("[data-app]")) {
    button.classList.toggle("running", running.includes(button.dataset.app));
  }
}

async function toggleApp(button) {
  if (button.classList.contains("busy")) return;
  button.classList.add("busy");
  const result = await post(`/api/apps/${button.dataset.app}`);
  button.classList.remove("busy");
  if (!result) return;
  toast(result.message);
  button.classList.add("done");
  setTimeout(() => button.classList.remove("done"), DONE_MS);
}

/** Tiles for programs added on the computer arrive later, so the container gets the listener. */
function startApps() {
  $(".apps").addEventListener("click", ({ target }) => {
    const button = target.closest("[data-app]");
    if (button) toggleApp(button);
  });
}

/** Shortcuts that run one action on the computer instead of opening a screen: folder, terminal. */
function startShortcuts() {
  for (const button of $$(".tools [data-run]")) {
    button.addEventListener("click", async () => {
      const result = await post(`/api/${button.dataset.run}`);
      if (result) toast(result.message);
    });
  }
}

addEventListener("resize", fit);
document.addEventListener("visibilitychange", () => (document.hidden ? disconnect() : connect()));
fit();
startScreens();
startApps();
startLayout();
startHistory();
startWords();
startProjects();
startLyrics();
startClock();
startGithub();
startShortcuts();
startMedia();
startPairing(() => location.reload());
showOffline(true);
connect();
