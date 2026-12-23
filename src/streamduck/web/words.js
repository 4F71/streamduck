import { ask } from "/static/dialog.js";
import { $, post, toast } from "/static/dom.js";
import { liveList } from "/static/list.js";
import { onScreen } from "/static/screens.js";

let items = [];
let list;
const listeners = [];

/** Same cleanup as on the server: leading and trailing punctuation is not part of the word. */
const bare = (word) => word.toLowerCase().replace(/^[^\p{L}]+|[^\p{L}]+$/gu, "");

export const isSaved = (word) => items.some((item) => item.word === bare(word));
export const isWord = (word) => bare(word) !== "";

/** Calls the listener whenever the word book changes. */
export const onWords = (listener) => listeners.push(listener);

function update(data) {
  if (!data) return false;
  items = data.items;
  showList();
  for (const listener of listeners) listener(items);
  return true;
}

export async function loadWords() {
  try {
    const response = await fetch("/api/words");
    if (response.ok) update(await response.json());
  } catch (error) {
    toast("Could not read the word book");
  }
}

/** Saves the word and shows its meaning; a word already in the book is only shown. */
export async function saveWord(word, line) {
  const wasSaved = isSaved(word);
  const data = await post("/api/words", { word, line });
  if (!update(data)) return;
  toast(`${data.item.word}: ${data.item.meaning}${wasSaved ? "" : " · added to your words"}`);
}

export const reviewWord = async (item, action) => update(await post(`/api/words/${item.id}/${action}`));

async function removeWord(item) {
  const answer = await ask({ title: `Delete "${item.word}"?`, text: "The word and its review history will be deleted.", confirm: "Delete" });
  if (answer && (await reviewWord(item, "remove"))) toast("Word deleted");
}

function showList() {
  list.show(
    items.map((item) => ({
      kind: item.due ? "due" : "later",
      title: `${item.word}: ${item.meaning}`,
      detail: `${item.line} · ${item.song}`,
      tone: item.due ? "warn" : "good",
      badge: item.due ? "Review" : "",
      actions: [{ label: "Delete", run: () => removeWord(item), isQuiet: true }],
    })),
  );
}

export function startWords() {
  list = liveList($("#words"), {
    filters: [["", "All"], ["due", "Due"], ["later", "Later"]],
    empty: "No words yet. Tap a word in the lyrics on the Spotify screen.",
  });
  onScreen("words", () => {
    loadWords();
  });
}
