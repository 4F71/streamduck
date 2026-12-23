/** Blurred color bubbles that drift slowly behind the panel. */
import { $, $$ } from "/static/dom.js";
import { element } from "/static/list.js";

const FADE_MS = 2400; // Matches the transition in glow.css.
// 60 fps was too heavy for the phone; on a blurred glow this interval looks the same.
const STEP_MS = 90;
const LIVE_MS = 400; // Beats newer than this drive the glow instead of the timer.
const FULL_TURN = 2 * Math.PI;
// Text must stay readable on the strongest beat, so text-heavy screens dim the glow a little.
// The clock does not.
const BASE_POWER = 0.26;
const BEAT_POWER = 0.32;
const COVERED_POWER = 0.8;
// Per bubble: center and reach (px), time per lap (seconds), size and the band it follows.
const BASS = 0;
const FULL = 1;
const PATHS = [
  { x: 350, y: 140, reachX: 70, reachY: 90, seconds: 23, size: 4.3, band: BASS },
  { x: 580, y: 220, reachX: 85, reachY: 65, seconds: 29, size: 4.4, band: BASS },
  { x: 560, y: 80, reachX: 80, reachY: 70, seconds: 37, size: 3.8, band: FULL },
  { x: 120, y: 190, reachX: 90, reachY: 80, seconds: 26, size: 4.1, band: FULL },
];

let shown = "";
let timer = null;
let elapsed = 0; // Time spent moving; pausing keeps the glow where it is.
let levels = [0, 0]; // Bass and overall beat measured on the computer, 0 to 1.
let lastBeat = -Infinity;

const bubble = (color) =>
  `radial-gradient(closest-side, ${color}, ${color}c4 28%, ${color}6b 54%, ${color}21 78%, ${color}00)`;

/** New colors fade in over the old ones, which are removed once they have faded out. */
export function showGlow(colors) {
  if (colors.join() === shown) return;
  shown = colors.join();
  const old = $$("#glow > div");
  const layer = element("div");
  for (const color of colors) {
    const item = element("i");
    item.style.backgroundImage = bubble(color);
    place(item, layer.children.length);
    layer.append(item);
  }
  $("#glow").append(layer);
  void layer.offsetWidth; // Start the transition from zero.
  layer.classList.add("on");
  for (const item of old) {
    item.classList.remove("on");
    setTimeout(() => item.remove(), FADE_MS);
  }
}

/** Applied to each bubble: fading the whole layer is too heavy for the phone's GPU. */
function power() {
  const isDim = $("#stage").classList.contains("covered") && !$("#clock").classList.contains("show");
  return (BASE_POWER + Math.max(...levels) * BEAT_POWER) * (isDim ? COVERED_POWER : 1);
}

/** Horizontal and vertical speeds differ so a bubble does not repeat the same path. */
function place(item, index) {
  const { x, y, reachX, reachY, seconds, size, band } = PATHS[index % PATHS.length];
  const turn = (FULL_TURN * elapsed) / seconds + index * 1.9;
  const swell = Math.sin(turn * 1.3) * 0.35 + levels[band] * 1.5;
  const left = x + reachX * Math.sin(turn);
  const top = y + reachY * Math.cos(turn * 0.7);
  item.style.transform = `translate(${left.toFixed(1)}px, ${top.toFixed(1)}px) scale(${(size + swell).toFixed(3)})`;
  item.style.opacity = ((0.55 + levels[band] * 0.45) * power()).toFixed(3);
}

function advance(milliseconds) {
  elapsed += milliseconds / 1000;
  for (const layer of $$("#glow > div")) $$("i", layer).forEach(place);
}

/** Without beat data the glow drifts at its own pace. */
function step() {
  if (document.hidden || performance.now() - lastBeat < LIVE_MS) return;
  levels = [0.4, 0.4];
  advance(STEP_MS);
}

/** Every measurement moves the glow; on a beat the bubbles grow and brighten. */
export function pulseGlow(next) {
  if (!timer || document.hidden) return;
  const now = performance.now();
  levels = next;
  advance(Math.min(now - lastBeat, STEP_MS));
  lastBeat = now;
}

/** The glow stops and dims when the music stops. */
export function moveGlow(isMoving) {
  const canMove = isMoving && !matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (canMove === Boolean(timer)) return;
  clearInterval(timer);
  timer = canMove ? setInterval(step, STEP_MS) : null;
  $("#glow").classList.toggle("still", !timer);
}
