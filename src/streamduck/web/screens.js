import { $, $$ } from "/static/dom.js";

const listeners = {};

/** Hides the home screen while another screen is open; only the glow stays behind it. */
const coverHome = () => $("#stage").classList.toggle("covered", Boolean($(".full.show")));

/** Registers a callback for when a screen opens; if it returns a function, that runs on close. */
export function onScreen(id, open) {
  listeners[id] = { open, close: null };
}

export function closeScreen(id) {
  const screen = $(`#${id}`);
  if (!screen.classList.contains("show")) return;
  screen.classList.remove("show");
  coverHome();
  if (document.activeElement) document.activeElement.blur();
  const listener = listeners[id];
  if (listener && listener.close) listener.close();
  if (listener) listener.close = null;
}

export function openScreen(id) {
  for (const screen of $$(".full.show")) if (screen.id !== id) closeScreen(screen.id);
  const screen = $(`#${id}`);
  if (screen.classList.contains("show")) return;
  screen.classList.add("show");
  coverHome();
  const listener = listeners[id];
  if (listener) listener.close = listener.open() || null;
}

export function startScreens() {
  for (const button of $$("[data-open]")) {
    button.addEventListener("click", () => openScreen(button.dataset.open));
  }
  for (const button of $$(".close")) {
    button.addEventListener("click", () => closeScreen(button.closest(".full").id));
  }
}
