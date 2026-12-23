import { $, $$, post, toast } from "/static/dom.js";
import { element } from "/static/list.js";
import { closeScreen, onScreen, openScreen } from "/static/screens.js";

const SLOTS = { tools: 5, apps: 5 };
const HOLD_MS = 550;
const MOVE_PX = 12;

let layout = null;
let selected = null; // { group, index }
let order = {}; // Group -> order in the editor; the first ones are on the home screen.

const toolTile = (id) => $(`.tools [data-open=${id}], .tools [data-run=${id}]`);
const appTile = (id) => $$(".apps [data-app]").find((tile) => tile.dataset.app === id);

/** Programs added on the computer have no icon, so the tile shows their first letter. */
function extraTile({ id, name }) {
  const tile = element("button", "tile app");
  tile.dataset.app = id;
  const disc = element("span", "disc letter");
  disc.append(element("i", "", name.trim().charAt(0).toUpperCase()));
  tile.append(disc, element("b", "", name));
  return tile;
}

function place(box, tiles, count) {
  tiles.forEach((tile, index) => {
    tile.hidden = index >= count;
    box.append(tile);
  });
}

function apply() {
  const appIds = layout.all_apps.map(({ id }) => id);
  for (const tile of $$(".apps [data-app]")) if (!appIds.includes(tile.dataset.app)) tile.remove();
  for (const app of layout.all_apps) if (!appTile(app.id)) $(".apps").append(extraTile(app));
  const sorted = (group, all) => [...layout[group], ...all.map(({ id }) => id).filter((id) => !layout[group].includes(id))];
  order = { tools: sorted("tools", layout.all_tools), apps: sorted("apps", layout.all_apps) };
  place($(".tools"), order.tools.map(toolTile), SLOTS.tools);
  place($(".apps"), order.apps.map(appTile), SLOTS.apps);
  $(".home").classList.toggle("mirrored", layout.mirrored);
  drawEditor();
}

async function save(change) {
  const next = { tools: layout.tools, apps: layout.apps, mirrored: layout.mirrored, ...change };
  const saved = await post("/api/layout", next);
  if (!saved) return;
  layout = saved;
  apply();
}

/** The first tap selects a tile; a second tap in the same row swaps the two. */
function choose(group, index) {
  const first = selected;
  if (!first || first.group !== group) selected = { group, index };
  else selected = null;
  if (!selected && first.index !== index) {
    const ids = [...order[group]];
    [ids[first.index], ids[index]] = [ids[index], ids[first.index]];
    save({ [group]: ids.slice(0, SLOTS[group]) });
  }
  drawEditor();
}

function drawRow(group, names) {
  const box = $(`#edit-${group}`);
  box.textContent = "";
  order[group].forEach((id, index) => {
    const source = (group === "tools" ? toolTile : appTile)(id);
    const slot = element("button", index < SLOTS[group] ? "slot" : "slot spare");
    const isSelected = selected && selected.group === group && selected.index === index;
    slot.classList.toggle("on", Boolean(isSelected));
    slot.setAttribute("aria-pressed", String(Boolean(isSelected)));
    slot.append($(".disc", source).cloneNode(true), element("b", "", names.find((item) => item.id === id).name));
    slot.addEventListener("click", () => choose(group, index));
    box.append(slot);
  });
}

function drawEditor() {
  drawRow("tools", layout.all_tools);
  drawRow("apps", layout.all_apps);
}

export async function loadLayout() {
  try {
    const response = await fetch("/api/layout");
    if (!response.ok) return;
    layout = await response.json();
    apply();
  } catch (error) {
    toast("Could not read the home screen layout");
  }
}

/** A long press on the home screen opens the editor; releasing it does not trigger the tile. */
function startHold() {
  const home = $(".home");
  let timer;
  let start = null;
  let wasHeld = false;
  const cancel = () => clearTimeout(timer);
  home.addEventListener("pointerdown", ({ clientX, clientY }) => {
    cancel();
    wasHeld = false;
    start = { clientX, clientY };
    timer = setTimeout(() => {
      if (!layout) return;
      wasHeld = true;
      openScreen("editor");
    }, HOLD_MS);
  });
  home.addEventListener("pointermove", ({ clientX, clientY }) => {
    if (start && Math.hypot(clientX - start.clientX, clientY - start.clientY) > MOVE_PX) cancel();
  });
  for (const name of ["pointerup", "pointercancel", "pointerleave"]) home.addEventListener(name, cancel);
  home.addEventListener("contextmenu", (event) => event.preventDefault());
  home.addEventListener("click", (event) => {
    if (!wasHeld) return;
    wasHeld = false;
    event.stopPropagation();
  }, true);
}

export function startLayout() {
  startHold();
  onScreen("editor", () => {
    selected = null;
    loadLayout(); // Pick up programs just added on the computer.
  });
  $("#mirror").addEventListener("click", () => save({ mirrored: !layout.mirrored }));
  $("#edit-done").addEventListener("click", () => closeScreen("editor"));
}
