import { ask } from "/static/dialog.js";
import { toast } from "/static/dom.js";

const LOCKED = 423;

const send = (path, body) =>
  fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

/** Sends a command; if the server wants a PIN, asks for it and retries once. */
export async function postWithPin(path, body = {}) {
  try {
    let response = await send(path, body);
    if (response.status === LOCKED) {
      const fields = [{ name: "pin", label: "PIN", isPin: true }];
      const answer = await ask({ title: "PIN required", text: "Enter it to make changes on GitHub.", confirm: "Unlock", fields });
      if (!answer) return null;
      const unlocked = await send("/api/pin", answer);
      response = unlocked.ok ? await send(path, body) : unlocked;
    }
    if (response.ok) return response.json();
    toast(await response.text());
  } catch (error) {
    toast("Could not reach the computer");
  }
  return null;
}
