import { $, plural, setText } from "/static/dom.js";

const STORAGE_KEY = "focus";
const PHASES = {
  work: { minutes: 25, label: "Focus", next: "break", isAutomatic: true, done: "Focus finished, break started" },
  break: { minutes: 5, label: "Break", next: "work", isAutomatic: false, done: "Break over, start when you are ready" },
};
const BEEP_HZ = 660;
const BEEPS = 3;

const lengthMs = (phase) => PHASES[phase].minutes * 60000;
const today = () => new Date().toDateString();
const initial = () => ({ phase: "work", endsAt: 0, leftMs: lengthMs("work"), rounds: 0, day: today() });

let state = initial();
let timer;
let audio;
let onFinish = () => {};

function save(next) {
  state = next;
  if (window.localStorage) localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  clearInterval(timer);
  if (state.endsAt) timer = setInterval(check, 1000); // Only while the timer is running.
  drawFocus();
}

function restore() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY));
    if (saved && PHASES[saved.phase] && Number.isFinite(saved.endsAt) && Number.isFinite(saved.leftMs)) return saved;
  } catch (error) {
    // Missing or corrupt state: start over.
  }
  return initial();
}

const remaining = () => (state.endsAt ? Math.max(0, state.endsAt - Date.now()) : state.leftMs);

/** Browsers allow sound only after a tap; the Start button provides it. */
function beep() {
  if (!audio) return;
  for (let index = 0; index < BEEPS; index += 1) {
    const tone = audio.createOscillator();
    const volume = audio.createGain();
    const start = audio.currentTime + index * 0.35;
    tone.frequency.value = BEEP_HZ;
    volume.gain.setValueAtTime(0.25, start);
    volume.gain.exponentialRampToValueAtTime(0.001, start + 0.28);
    tone.connect(volume);
    volume.connect(audio.destination);
    tone.start(start);
    tone.stop(start + 0.3);
  }
}

function check() {
  if (remaining() > 0) return drawFocus();
  const { next, isAutomatic, done } = PHASES[state.phase];
  const isWork = state.phase === "work";
  const rounds = (state.day === today() ? state.rounds : 0) + (isWork ? 1 : 0);
  save({
    phase: next,
    endsAt: isAutomatic ? Date.now() + lengthMs(next) : 0,
    leftMs: lengthMs(next),
    rounds,
    day: today(),
  });
  beep();
  onFinish(done);
}

function toggle() {
  const Audio = window.AudioContext || window.webkitAudioContext;
  if (!audio && Audio) audio = new Audio();
  if (audio) audio.resume();
  if (state.endsAt) save({ ...state, leftMs: remaining(), endsAt: 0 });
  else save({ ...state, endsAt: Date.now() + state.leftMs });
}

function reset() {
  save({ ...state, phase: "work", endsAt: 0, leftMs: lengthMs("work") });
}

export function drawFocus() {
  const seconds = Math.ceil(remaining() / 1000);
  const { label } = PHASES[state.phase];
  const pad = (value) => String(value).padStart(2, "0");
  setText("#focus-time", `${pad(Math.floor(seconds / 60))}:${pad(seconds % 60)}`);
  setText("#focus-label", label);
  setText("#focus-toggle", state.endsAt ? "Pause" : state.leftMs < lengthMs(state.phase) ? "Resume" : "Start");
  setText("#focus-rounds", `${plural(state.day === today() ? state.rounds : 0, "round")} today`);
  $("#focus-ring").style.strokeDasharray = `${(100 * remaining()) / lengthMs(state.phase)} 100`;
  $("[data-face=focus]").classList.toggle("break", state.phase === "break");
}

export function startFocus(finish) {
  onFinish = finish;
  for (const [id, action] of [["#focus-toggle", toggle], ["#focus-reset", reset]]) {
    $(id).addEventListener("click", (event) => {
      event.stopPropagation(); // Keep the clock's navigation buttons hidden.
      action();
    });
  }
  state = restore();
  // A round that ran out while the app was closed is reset silently.
  if (state.endsAt && state.endsAt < Date.now()) reset();
  else save(state);
}
