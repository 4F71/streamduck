import { resetColors, useCover } from "/static/cover-color.js";
import { $, $$, post, setScale, setText } from "/static/dom.js";
import { moveGlow } from "/static/glow.js";

const VOLUME_DELAY_MS = 120;
const VOLUME_SETTLE_MS = 1500;
const MESSAGES = {
  closed: ["Spotify is closed", "Open it on the computer to see it here"],
  error: ["Could not read Spotify", "The computer did not allow access"],
};

let media = { state: "closed" };
let receivedAt = 0;
let artUrl = "";
let volumeTouchedAt = -Infinity;
let songListener = () => {};

export const mediaSong = () => (media.state === "ready" ? `${media.title}\n${media.artist}\n${media.album}` : "");
export const onSong = (listener) => {
  songListener = listener;
};

export function mediaPosition() {
  const passed = media.playing ? (performance.now() - receivedAt) / 1000 : 0;
  return Math.min(media.length || Infinity, media.position + passed);
}

const clock = (seconds) =>
  `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;

function setIcon(isPlaying) {
  for (const button of $$(".play")) {
    button.innerHTML = `<svg><use href="/static/icon/icons.svg#${isPlaying ? "pause" : "play"}-fill"/></svg>`;
  }
}

function showArt(url) {
  if (url === artUrl) return;
  artUrl = url;
  if (!url) resetColors();
  for (const image of $$(".art")) {
    image.hidden = true;
    if (!url) continue;
    image.onload = () => {
      image.hidden = false;
      useCover(image);
    };
    image.onerror = () => {
      if (artUrl === url) artUrl = null; // Retried on the next media event.
    };
    image.src = `/api/art?v=${encodeURIComponent(url.split("/").pop())}`;
  }
}

function tick() {
  if (media.state !== "ready") return;
  const position = mediaPosition();
  setScale("[data-progress]", media.length ? position / media.length : 0);
  setText("#elapsed", clock(position));
  setText("#length", media.length ? clock(media.length) : "");
}

export const mediaPlaying = () => media.state === "ready" && Boolean(media.playing);

/** Slides the new song's title in from below. */
function enterTitle() {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const frames = [{ opacity: 0, transform: "translateY(14px)" }, { opacity: 1, transform: "none" }];
  for (const element of $$("[data-title], [data-artist]")) {
    element.animate(frames, { duration: 420, easing: "cubic-bezier(.2, .8, .2, 1)" });
  }
}

export function showMedia(data) {
  const lastSong = mediaSong();
  media = data;
  receivedAt = performance.now();
  const isReady = data.state === "ready";
  const [title, artist] = isReady ? [data.title || "Spotify", data.artist] : MESSAGES[data.state];
  setText("[data-title]", title);
  setText("[data-artist]", artist);
  $(".song .play").hidden = !isReady;
  $(".controls").hidden = !isReady;
  $(".volume").hidden = !isReady || data.volume === null;
  $(".times").hidden = !isReady;
  if (!isReady) setScale("[data-progress]", 0);
  setIcon(isReady && data.playing);
  moveGlow(mediaPlaying());
  showArt(isReady ? data.art : "");
  const isDragging = performance.now() - volumeTouchedAt < VOLUME_SETTLE_MS;
  if (isReady && data.volume !== null && !isDragging) $("#volume").value = Math.round(data.volume * 100);
  if (mediaSong() !== lastSong) enterTitle();
  tick();
  songListener();
}

export function startMedia() {
  setIcon(false);
  resetColors();
  moveGlow(false);
  for (const button of $$("[data-media]")) {
    button.addEventListener("click", () => post(`/api/media/${button.dataset.media}`));
  }
  let timer;
  $("#volume").addEventListener("input", ({ target }) => {
    volumeTouchedAt = performance.now();
    clearTimeout(timer);
    timer = setTimeout(() => post("/api/media/volume", { volume: target.value / 100 }), VOLUME_DELAY_MS);
  });
  setInterval(tick, 1000);
}
