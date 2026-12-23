import { $, $$, LOCALE } from "/static/dom.js";

const MINUTE = 60;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

export function element(tag, className = "", text = "") {
  return Object.assign(document.createElement(tag), { className, textContent: text });
}

export function ago(seconds) {
  const passed = Math.max(0, Date.now() / 1000 - seconds);
  if (passed < MINUTE) return "now";
  if (passed < HOUR) return `${Math.floor(passed / MINUTE)} min`;
  if (passed < DAY) return `${Math.floor(passed / HOUR)} h`;
  return new Date(seconds * 1000).toLocaleDateString(LOCALE, { day: "numeric", month: "short" });
}

export function clockTime(seconds) {
  const date = new Date(seconds * 1000);
  const time = date.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
  const isToday = date.toDateString() === new Date().toDateString();
  return isToday ? time : `${date.toLocaleDateString(LOCALE, { day: "numeric", month: "short" })} ${time}`;
}

/** item: { title, detail, time, tone, badge, actions: [{label, run}], open } */
function row(item) {
  const box = element("div", `item ${item.tone || ""}`);
  const text = element(item.open ? "button" : "div", "item-text");
  text.append(element("b", "", item.title), element("small", "", item.detail || ""));
  if (item.open) text.addEventListener("click", item.open);
  box.append(element("i", "dot"), text);
  if (item.badge) box.append(element("span", "badge", item.badge));
  if (item.time) box.append(element("time", "", item.time));
  for (const { label, run, isQuiet } of item.actions || []) {
    const button = element("button", isQuiet ? "action quiet" : "action", label);
    button.addEventListener("click", () => run(button));
    box.append(button);
  }
  return box;
}

const matches = (item, query) =>
  `${item.title} ${item.detail || ""} ${item.badge || ""}`.toLowerCase().includes(query);

/** Live list with search and filter chips. Unchanged content is not redrawn, to keep the scroll. */
export function liveList(screen, { filters = [], empty = "Nothing here", onFilter = () => {} } = {}) {
  const body = $(".items", screen);
  const search = $("input[type=search]", screen);
  const chips = $(".chips", screen);
  let items = [];
  let filter = "";
  let drawn = "";

  function draw() {
    const query = search ? search.value.trim().toLowerCase() : "";
    const shown = items.filter((item) => (!filter || [].concat(item.kind).includes(filter)) && matches(item, query));
    const signature = JSON.stringify(shown);
    if (signature === drawn) return;
    drawn = signature;
    body.textContent = "";
    if (shown.length) body.append(...shown.map(row));
    else body.append(element("p", "empty", query ? "No matches" : typeof empty === "function" ? empty() : empty));
  }

  function choose(kind) {
    filter = kind;
    for (const chip of $$(".chip", chips)) chip.classList.toggle("on", chip.dataset.kind === kind);
    body.scrollTop = 0;
    onFilter(kind);
  }

  for (const [kind, label] of filters) {
    const chip = element("button", "chip", label);
    chip.dataset.kind = kind;
    chip.addEventListener("click", () => {
      choose(kind);
      drawn = "";
      draw();
    });
    chip.classList.toggle("on", kind === filter);
    chips.append(chip);
  }
  if (search) search.addEventListener("input", draw);
  return {
    filter: choose,
    show(next) {
      items = next;
      draw();
    },
    message(text) {
      drawn = "";
      body.textContent = "";
      body.append(element("p", "empty", text));
    },
  };
}
