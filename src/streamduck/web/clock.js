import { $, $$, LOCALE, toast } from "/static/dom.js";
import { drawCards, openCards, startCards } from "/static/cards.js";
import { drawFocus, startFocus } from "/static/focus.js";
import { element } from "/static/list.js";
import { onScreen, openScreen } from "/static/screens.js";
import { timeWords } from "/static/time-words.js";

const FACES = ["big", "flip", "analog", "words", "dots", "focus", "cards"];
const STORAGE_KEY = "clock-face";
const CONTROLS_MS = 3000;
const SWIPE_PX = 40;
const TICK_MARKS = 60;
const HOURS = 24;

let face = 0;
// Computer's local time minus the phone's UTC time. Uses the phone's time zone until synced.
let offsetMs = -new Date().getTimezoneOffset() * 60000;
let controlsTimer;

const pad = (value) => String(value).padStart(2, "0");

/** The computer's time. Read with UTC getters so the phone's time zone does not interfere. */
function readTime() {
  const now = new Date(Date.now() + offsetMs);
  return { now, hours: now.getUTCHours(), minutes: now.getUTCMinutes(), seconds: now.getUTCSeconds() };
}

export async function syncTime() {
  try {
    const response = await fetch("/api/time");
    if (!response.ok) return;
    offsetMs = (await response.json()).local - Date.now();
  } catch (error) {
    // Offline: keep the last known offset.
  }
}

function setChanged(target, value) {
  if (target.textContent !== value) target.textContent = value;
}

function drawFlip(card, value) {
  const [top, bottom, foldTop, foldBottom] = $$("span", card);
  const old = top.textContent;
  if (old === value) return;
  top.textContent = value;
  foldTop.textContent = old;
  foldBottom.textContent = value;
  if (!old) {
    bottom.textContent = value;
    return;
  }
  card.classList.remove("turn");
  void card.offsetWidth; // Restart the animation.
  card.classList.add("turn");
  setTimeout(() => {
    bottom.textContent = value;
    card.classList.remove("turn");
  }, 600);
}

const DRAW = {
  focus: drawFocus,
  cards: drawCards,
  big({ hours, minutes }) {
    setChanged($("#big-time"), `${pad(hours)}:${pad(minutes)}`);
  },
  flip({ hours, minutes }) {
    drawFlip($("#flip-hours"), pad(hours));
    drawFlip($("#flip-minutes"), pad(minutes));
  },
  analog({ hours, minutes, seconds }) {
    const turn = (id, degrees) => $(id).setAttribute("transform", `rotate(${degrees} 100 100)`);
    turn("#hand-hour", (hours % 12) * 30 + minutes / 2);
    turn("#hand-minute", minutes * 6);
    turn("#hand-second", seconds * 6);
    setChanged($("#analog-time"), `${pad(hours)}:${pad(minutes)}`);
  },
  words({ hours, minutes }) {
    setChanged($("#words-time"), timeWords(hours, minutes));
  },
  dots({ hours, minutes }) {
    setChanged($("#dots-time"), `${pad(hours)}:${pad(minutes)}`);
    $$("#minute-dots i").forEach((dot, index) => dot.classList.toggle("on", index < minutes));
    $$("#hour-dots i").forEach((dot, index) => dot.classList.toggle("on", index < hours));
  },
};

function draw() {
  const time = readTime();
  const date = time.now.toLocaleDateString(LOCALE, { day: "numeric", month: "long", weekday: "long", timeZone: "UTC" });
  for (const target of $$("[data-date]")) setChanged(target, date);
  DRAW[FACES[face]](time);
}

/** The clock at the top right of the home screen. */
function drawHomeTime() {
  const { hours, minutes } = readTime();
  const text = `${pad(hours)}:${pad(minutes)}`;
  if ($(".time").textContent === text) return;
  $(".time").textContent = text;
  $(".time").setAttribute("aria-label", `${text}, open the clock`);
}

function showControls() {
  $("#clock").classList.add("controls-on");
  clearTimeout(controlsTimer);
  controlsTimer = setTimeout(() => $("#clock").classList.remove("controls-on"), CONTROLS_MS);
}

function choose(index) {
  face = (index + FACES.length) % FACES.length;
  if (window.localStorage) localStorage.setItem(STORAGE_KEY, FACES[face]);
  for (const target of $$(".face")) target.classList.toggle("on", target.dataset.face === FACES[face]);
  $$("#face-dots i").forEach((dot, position) => dot.classList.toggle("on", position === face));
  if (FACES[face] === "cards") openCards();
  draw();
}

function buildMarks() {
  const marks = Array.from({ length: TICK_MARKS }, (_, index) => {
    const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
    const isHour = index % 5 === 0;
    for (const [name, value] of Object.entries({ x1: 100, x2: 100, y1: 8, y2: isHour ? 22 : 13 })) {
      line.setAttribute(name, value);
    }
    line.setAttribute("class", isHour ? "mark hour" : "mark");
    line.setAttribute("transform", `rotate(${index * 6} 100 100)`);
    return line;
  });
  $("#marks").append(...marks);
  $("#minute-dots").append(...Array.from({ length: TICK_MARKS }, () => element("i")));
  $("#hour-dots").append(...Array.from({ length: HOURS }, () => element("i")));
  $("#face-dots").append(...FACES.map(() => element("i")));
}

function startSwipe() {
  let startX = 0;
  $("#clock").addEventListener("touchstart", ({ touches }) => {
    startX = touches[0].clientX;
  });
  $("#clock").addEventListener("touchend", ({ changedTouches }) => {
    const moved = changedTouches[0].clientX - startX;
    if (Math.abs(moved) > SWIPE_PX) choose(face + (moved < 0 ? 1 : -1));
  });
}

/** Shows the timer when time is up, unless another screen is in use. */
function showFocus(message) {
  toast(message);
  const open = $(".full.show");
  if (open && open.id !== "clock") return;
  openScreen("clock");
  choose(FACES.indexOf("focus"));
}

export function startClock() {
  buildMarks();
  drawHomeTime();
  setInterval(drawHomeTime, 1000);
  startFocus(showFocus);
  startCards();
  startSwipe();
  $("#clock").addEventListener("click", showControls);
  $("#face-previous").addEventListener("click", () => choose(face - 1));
  $("#face-next").addEventListener("click", () => choose(face + 1));
  onScreen("clock", () => {
    let timer;
    // Draws on the second boundary so delays do not add up.
    const tick = () => {
      draw();
      timer = setTimeout(tick, 1000 - ((Date.now() + offsetMs) % 1000));
    };
    const saved = window.localStorage ? localStorage.getItem(STORAGE_KEY) : FACES[face];
    choose(Math.max(0, FACES.indexOf(saved)));
    showControls();
    syncTime().then(() => {
      clearTimeout(timer);
      if ($("#clock").classList.contains("show")) tick();
    });
    return () => clearTimeout(timer);
  });
}
