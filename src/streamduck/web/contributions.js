import { $, $$, LOCALE, plural, setText } from "/static/dom.js";
import { element } from "/static/list.js";

const DAYS = 7;
const MIN_LABEL_WEEKS = 3; // Keeps month names from overlapping.
const number = (value) => value.toLocaleString(LOCALE);

function dateText(iso, options = { day: "numeric", month: "short" }) {
  return iso ? new Date(`${iso}T12:00:00`).toLocaleDateString(LOCALE, options) : "";
}

const range = ({ from, to }) => (from === to ? dateText(from) : `${dateText(from)} – ${dateText(to)}`);

function drawCalendar(weeks) {
  const days = weeks.flat();
  const cells = days.map(({ level }) => element("i", `l${level}`));
  // The first week may be partial; shift its first day so every column starts on Sunday.
  if (cells.length) {
    cells[0].style.gridRowStart = DAYS - weeks[0].length + 1;
    cells[cells.length - 1].classList.add("today");
  }
  $("#calendar").textContent = "";
  $("#calendar").append(...cells);

  const months = $("#months");
  months.textContent = "";
  let month = "";
  let lastLabel = -MIN_LABEL_WEEKS;
  weeks.forEach((week, index) => {
    const name = dateText(week[0].date, { month: "short" });
    if (name === month) return;
    month = name;
    if (index - lastLabel < MIN_LABEL_WEEKS || index > weeks.length - MIN_LABEL_WEEKS) return;
    lastLabel = index;
    const label = element("span", "", name);
    label.style.gridColumnStart = index + 1;
    months.append(label);
  });
}

let drawn = "";
export function showStats(stats) {
  const signature = JSON.stringify(stats);
  if (signature === drawn) return;
  drawn = signature;
  for (const target of $$("[data-stat]")) target.textContent = number(stats[target.dataset.stat]);
  setText("#total-since", stats.since ? `since ${dateText(stats.since, { month: "short", year: "numeric" })}` : "");
  setText("#streak", String(stats.streak.days));
  setText("#streak-dates", range(stats.streak));
  setText("#longest", plural(stats.longest.days, "day"));
  setText("#longest-dates", range(stats.longest));
  // The ring shows how close the current streak is to the longest one.
  const share = stats.longest.days ? (100 * stats.streak.days) / stats.longest.days : 0;
  $("#ring").style.strokeDasharray = `${share} 100`;
  drawCalendar(stats.weeks);
}
