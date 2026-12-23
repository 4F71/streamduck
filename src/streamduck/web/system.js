import { ask } from "/static/dialog.js";
import { $, $$, post, setScale, setText, toast } from "/static/dom.js";
import { element } from "/static/list.js";

const GIB = 1024 ** 3;
const number = (value, digits) => value.toFixed(digits);
const gib = (bytes, digits = 1) => number(bytes / GIB, digits);

function rate(bytes) {
  return bytes < 1e6 ? `${Math.round(bytes / 1e3)} KB/s` : `${number(bytes / 1e6, 1)} MB/s`;
}

function showRam({ total, used, cache, free }) {
  // "Free" is what a new program could use; the cache is released when needed.
  setText("[data-ram-left]", gib(total - used));
  setText("#ram-used", `${gib(used)} / ${gib(total, 0)} GB`);
  setText("#ram-percent", `${Math.round((100 * used) / total)}% used`);
  setText("#ram-cache", `${gib(cache)} GB`);
  setText("#ram-free", `${gib(free)} GB`);
  setScale("#ram-bar", 1 - used / total);
  $("#s-used").style.flex = used / total;
  $("#s-cache").style.flex = cache / total;
  $("#s-free").style.flex = free / total;
}

function showCpu({ usage, cores, temp }) {
  setText("#cpu", String(Math.round(usage)));
  setText("#cpu-temp", temp === null ? "" : `${Math.round(temp)}°`);
  const box = $("#cores");
  while (box.children.length < cores.length) box.append(document.createElement("i"));
  $$("i", box).forEach((bar, index) => bar.style.setProperty("--v", Math.max(3, cores[index])));
}

const GPU_STATES = { asleep: "Asleep", missing: "Not found", unknown: "Unavailable" };
function showGpu(gpu) {
  const isActive = gpu.state === "active";
  setText("#gpu", isActive ? String(Math.round(gpu.usage)) : "–");
  setText("#gpu-state", GPU_STATES[gpu.state] || "");
  $("#gpu-state").hidden = isActive;
  setText("#gpu-unit", isActive ? "% used" : "");
  setText("#gpu-temp", isActive ? `${Math.round(gpu.temp)}°` : "–");
  setText("#vram", isActive ? `${number(gpu.used / 1024, 1)} / ${number(gpu.total / 1024, 0)} GB` : "–");
  setScale("#vram-bar", isActive ? gpu.used / gpu.total : 0);
}

export function showSystem(data) {
  if (data.state === "error") {
    setText("[data-ram-left]", "–");
    setText("#cpu", "–");
    return;
  }
  showRam(data.ram);
  showCpu(data.cpu);
  showGpu(data.gpu);
  setText("#swap", `${gib(data.swap.used)} / ${gib(data.swap.total, 0)} GB`);
  setText("#disk", gib(data.disk.free, 0));
  setText("#disk-total", `${gib(data.disk.total, 0)} GB`);
  setScale("#disk-bar", 1 - data.disk.free / data.disk.total);
  setText("#down", rate(data.net.down));
  setText("#up", rate(data.net.up));
}

export function showExtras(data) {
  if (data.state === "error") return;
  const { docker, top } = data;
  showDocker(docker);
  setText("#ram-top", top.length ? `Top: ${top[0].name}` : "");
  showTop(top);
}

function containerRow({ name, status, ports }) {
  const row = element("p");
  row.append(element("b", "", name), [status, ports].filter(Boolean).join(" · "));
  return row;
}

// Running containers only, like `docker ps`. An unchanged list is not redrawn, to keep the scroll.
let lastContainers = "";
function showDocker(docker) {
  setText("#docker", docker ? `${docker.running} / ${docker.total}` : "Unavailable");
  const signature = JSON.stringify(docker);
  if (signature === lastContainers) return;
  lastContainers = signature;
  const box = $("#containers");
  const { scrollTop } = box;
  const empty = docker ? "No running containers" : "Docker is not responding";
  const rows = docker ? docker.containers.map(containerRow) : [];
  box.textContent = "";
  box.append(...(rows.length ? rows : [element("p", "", empty)]));
  box.scrollTop = scrollTop;
}

async function closeProgram({ name, bytes, warning }, button) {
  const answer = await ask({
    title: `Close ${name}?`,
    text: `It is using about ${gib(bytes)} GB. ${warning}`,
    confirm: "Close",
  });
  if (!answer) return;
  button.disabled = true;
  const result = await post(`/api/programs/${encodeURIComponent(name)}/quit`);
  button.disabled = false;
  if (result) toast(result.message);
}

function topRow(program) {
  const row = element("div", "program");
  row.append(element("b", "", program.name), element("span", "", `${gib(program.bytes)} GB`));
  if (program.warning) {
    const button = element("button", "action", "Close");
    button.setAttribute("aria-label", `Close ${program.name}`);
    button.addEventListener("click", () => closeProgram(program, button));
    row.append(button);
  }
  return row;
}

// An unchanged list is not redrawn, to keep the scroll and any pressed button.
let lastTop = "";
function showTop(programs) {
  const signature = programs.map(({ name, bytes }) => name + gib(bytes)).join();
  if (signature === lastTop) return;
  lastTop = signature;
  const box = $("#top");
  const { scrollTop } = box;
  box.textContent = "";
  box.append(...programs.map(topRow));
  box.scrollTop = scrollTop;
}
