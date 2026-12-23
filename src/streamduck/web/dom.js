export const LOCALE = "en-GB"; // 24-hour clock, day before month.
/** plural(1, "change") -> "1 change", plural(3, "change") -> "3 changes" */
export const plural = (count, noun) => `${count} ${noun}${count === 1 ? "" : "s"}`;
export const $ = (selector, root = document) => root.querySelector(selector);
export const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

export function setText(selector, value) {
  for (const element of $$(selector)) if (element.textContent !== value) element.textContent = value;
}

export const setScale = (selector, ratio) => {
  const value = `scaleX(${Math.max(0, Math.min(1, ratio || 0))})`;
  for (const element of $$(selector)) element.style.transform = value;
};

let toastTimer;
export function toast(message) {
  const element = $("#toast");
  element.textContent = message;
  element.classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => element.classList.remove("on"), 2200);
}

/** Sends a command. Returns the response, or shows the server's error message. */
export async function post(path, body = {}) {
  let response;
  try {
    response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch (error) {
    toast("Could not reach the computer");
    return null;
  }
  if (response.ok) return response.json();
  toast(await response.text());
  return null;
}
