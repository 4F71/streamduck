import { $ } from "/static/dom.js";

const CODE_LENGTH = 8;
const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "Delete", "0"];

export function startPairing(onPaired) {
  let code = "";
  let isSubmitting = false;
  const draw = () => {
    $("#code").textContent = code.padEnd(CODE_LENGTH, "·").replace(/(.{4})/, "$1 ");
  };
  async function submit() {
    let isPaired = false;
    isSubmitting = true;
    try {
      const response = await fetch("/api/pair", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code }),
      });
      isPaired = response.ok;
      $("#pair-error").textContent = response.ok ? "" : await response.text();
    } catch (error) {
      $("#pair-error").textContent = "Could not reach the computer.";
    }
    isSubmitting = false;
    code = "";
    draw();
    if (isPaired) onPaired();
  }
  for (const key of KEYS) {
    const button = Object.assign(document.createElement("button"), { textContent: key });
    button.addEventListener("click", () => {
      if (isSubmitting) return;
      if (key === "Delete") code = code.slice(0, -1);
      else if (code.length < CODE_LENGTH) code += key;
      draw();
      if (code.length === CODE_LENGTH && key !== "Delete") submit();
    });
    $("#keys").append(button);
  }
  draw();
}
