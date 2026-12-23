import { $ } from "/static/dom.js";
import { element } from "/static/list.js";

/** Asks for confirmation or text. Resolves to null on cancel, otherwise to the field values. */
export function ask({ title, text = "", confirm, fields = [] }) {
  const dialog = $("#dialog");
  const form = element("form", "dialog-card");
  const inputs = fields.map(({ name, label, isLong, isPin }) => {
    const input = element(isLong ? "textarea" : "input");
    Object.assign(input, { name, placeholder: label, autocomplete: "off" });
    if (!isLong) input.type = isPin ? "password" : "text";
    if (isPin) Object.assign(input, { inputMode: "numeric", maxLength: 8 });
    input.setAttribute("aria-label", label);
    return input;
  });
  const cancel = Object.assign(element("button", "action quiet", "Cancel"), { type: "button" });
  const accept = Object.assign(element("button", "action main", confirm), { type: "submit" });
  const buttons = element("div", "dialog-buttons");
  buttons.append(cancel, accept);
  form.append(element("h2", "", title), element("p", "", text), ...inputs, buttons);
  dialog.textContent = "";
  dialog.append(form);
  dialog.hidden = false;
  return new Promise((resolve) => {
    const finish = (value) => {
      if (document.activeElement) document.activeElement.blur();
      dialog.hidden = true;
      resolve(value);
    };
    cancel.addEventListener("click", () => finish(null));
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      finish(Object.fromEntries(inputs.map((input) => [input.name, input.value])));
    });
  });
}
