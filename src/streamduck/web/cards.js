import { $, plural, setText } from "/static/dom.js";
import { element } from "/static/list.js";
import { openScreen } from "/static/screens.js";
import { loadWords, onWords, reviewWord } from "/static/words.js";

let queue = [];
let total = 0;
let isRevealed = false;
let isSending = false;

/** Highlights the studied word in its line; the text itself is unchanged. */
function lineWithWord({ line, word }) {
  const literal = word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const found = new RegExp(`(?<!\\p{L})${literal}(?!\\p{L})`, "iu").exec(line);
  if (!found) return [line];
  const start = found.index;
  const end = start + word.length;
  return [line.slice(0, start), element("mark", "", line.slice(start, end)), line.slice(end)];
}

function draw() {
  const card = queue[0];
  $("#card").classList.toggle("revealed", Boolean(card) && isRevealed);
  $("#card-show").hidden = !card || isRevealed;
  $("#card-known").hidden = $("#card-again").hidden = !card || !isRevealed;
  setText("#card-count", card ? `${queue.length} left` : "");
  if (!card) {
    setText("#card-word", total ? "Done for today" : "No words yet");
    $("#card-line").textContent = total ? `${plural(total, "word")} in your word book.` : "Tap a word in the lyrics to add it here.";
    setText("#card-meaning", "");
    setText("#card-translation", "");
    return;
  }
  setText("#card-word", card.word);
  $("#card-line").textContent = "";
  $("#card-line").append(...lineWithWord(card));
  setText("#card-meaning", card.meaning);
  setText("#card-translation", card.translation);
}

function show(items) {
  const current = queue[0];
  total = items.length;
  queue = items.filter((item) => item.due).reverse(); // Oldest words come first.
  if (!current || !queue[0] || current.id !== queue[0].id) isRevealed = false;
  draw();
}

async function answer(action) {
  if (isSending || !queue.length) return;
  isSending = true;
  await reviewWord(queue[0], action);
  isSending = false;
}

export function drawCards({ hours, minutes }) {
  setText("#card-time", `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}`);
}

export const openCards = loadWords;

export function startCards() {
  onWords(show);
  $("#card-show").addEventListener("click", () => {
    isRevealed = true;
    draw();
  });
  $("#card-known").addEventListener("click", () => answer("known"));
  $("#card-again").addEventListener("click", () => answer("again"));
  $("#card-book").addEventListener("click", () => openScreen("words"));
}
