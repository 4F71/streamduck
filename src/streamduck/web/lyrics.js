import { $, $$, setText, toast } from "/static/dom.js";
import { element } from "/static/list.js";
import { mediaPlaying, mediaPosition, mediaSong, onSong } from "/static/media.js";
import { closeScreen, onScreen } from "/static/screens.js";
import { isSaved, isWord, loadWords, onWords, saveWord } from "/static/words.js";

const TICK_MS = 80;
const WORD_LEAD_SECONDS = 0.05;
const SKIP_MS = 3000;
const BROWSE_MS = 5000; // How long after a manual scroll the sung line comes back.
const GIVE_UP_MS = 45000; // Without lyrics for this long, go back to the home screen.
const LEAD_SECONDS = 0.25; // Light the line up just before it is sung.

let shownSong = "";
let lines = [];
let active = -1;
let activeWord = -1;
let isOpen = false;
let texts = [];
let wantsTranslation = false; // Off at startup; once on, stays on until turned off.
let isTranslated = false;
let translationTimer;
let isBrowsing = false; // The user is scrolling by hand, so the view does not follow the song.
let isTouching = false;
let browseTimer;
let leaveTimer = null;
const pendingSongs = new Set(); // Songs awaiting translation, so none is sent twice.
let wordMap = {}; // Line -> index of each word in the translated line.

function message(text) {
  lines = [];
  resetTranslation([]);
  $("#lines").textContent = "";
  setText("#word-sync", "");
  setText("#lyrics-note", text);
  leaveLater();
}

/** Counts while the screen has no lyrics; another song without lyrics does not start it over. */
function leaveLater() {
  if (isOpen && !leaveTimer) leaveTimer = setTimeout(() => closeScreen("player"), GIVE_UP_MS);
}

function stay() {
  clearTimeout(leaveTimer);
  leaveTimer = null;
}

/** A touch means the screen is in use, so the wait starts over. */
function restartLeaving() {
  if (!leaveTimer) return;
  stay();
  leaveLater();
}

function highlight() {
  if (!lines.length) return;
  const now = mediaPosition() + LEAD_SECONDS;
  const next = lastBefore(lines, now);
  if (next === active) return highlightWord();
  const rows = $("#lines").children;
  if (rows[active]) rows[active].classList.remove("on");
  active = next;
  activeWord = -2;
  if (rows[active]) rows[active].classList.add("on");
  follow();
}

/** Centers the sung line, unless the user is scrolling by hand. */
function follow() {
  const row = $("#lines").children[Math.max(active, 0)];
  if (isBrowsing || !lines.length || !row) return;
  const box = $("#lyrics");
  box.scrollTo({ top: row.offsetTop - (box.clientHeight - row.offsetHeight) / 2, behavior: "smooth" });
}

function setBrowsing(value) {
  isBrowsing = value;
  $("#lyrics").classList.toggle("browsing", value);
}

function stopBrowsing() {
  clearTimeout(browseTimer);
  if (!isBrowsing) return;
  setBrowsing(false);
  follow();
}

/** While the music is paused the user is reading, so wait until it plays again. */
function returnLater() {
  clearTimeout(browseTimer);
  browseTimer = setTimeout(() => (mediaPlaying() ? stopBrowsing() : returnLater()), BROWSE_MS);
}

function dragLines() {
  if (!lines.length) return;
  isTouching = true;
  clearTimeout(browseTimer);
  if (!isBrowsing) setBrowsing(true);
}

/** A finger resting on the lyrics after a scroll keeps them in place. */
function holdLines() {
  if (isBrowsing) dragLines();
}

function releaseLines() {
  isTouching = false;
  if (isBrowsing) returnLater();
}

function watchBrowsing() {
  const box = $("#lyrics");
  box.addEventListener("touchstart", holdLines, { passive: true });
  box.addEventListener("touchmove", dragLines, { passive: true });
  box.addEventListener("touchend", releaseLines);
  box.addEventListener("touchcancel", releaseLines);
  // The list keeps gliding for a while after the finger is lifted.
  box.addEventListener("scroll", () => isBrowsing && !isTouching && returnLater(), { passive: true });
}

function lastBefore(items, now) {
  let index = -1;
  while (index + 1 < items.length && items[index + 1].time <= now) index += 1;
  return index;
}

/** Colors the word being sung; words already sung stay white. */
function highlightWord() {
  if (active < 0) return;
  const next = lastBefore(lines[active].words, mediaPosition() + WORD_LEAD_SECONDS);
  if (next === activeWord) return;
  activeWord = next;
  const row = $("#lines").children[active];
  lines[active].words.forEach((word, index) => {
    row.children[index].className = index === next ? "now" : index < next ? "sung" : "";
  });
  const map = wordMap[lines[active].text] || [];
  // If the word timings split the line differently, the mapping is off; skip that line.
  const target = map.length === lines[active].words.length && next >= 0 ? map[next] : -1;
  $$("small span", row).forEach((word, index) => {
    word.className = index === target ? "now" : "";
  });
}

function lineRow(line) {
  const row = element("p", "", line.words.length ? "" : line.text || "♪");
  row.append(...line.words.map((word) => element("span", "", word.text)));
  return row;
}

function plainRow(text) {
  const row = element("p", "", text ? "" : "♪");
  row.append(...text.split(/\s+/).map((word) => element("span", "", `${word} `)));
  return row;
}

/** Underlines saved words. Uses an attribute because highlighting overwrites the class. */
function markSaved() {
  for (const word of $$("#lines p > span")) word.toggleAttribute("data-saved", isSaved(word.textContent));
}

async function tapWord({ target }) {
  if (!target.matches("#lines p > span") || !isWord(target.textContent)) return;
  if (target.hasAttribute("data-asking")) return;
  const row = target.parentNode;
  target.setAttribute("data-asking", "");
  await saveWord(target.textContent, texts[[...$("#lines").children].indexOf(row)]);
  target.removeAttribute("data-asking");
}

function draw(data) {
  active = -2;
  lines = data.lines;
  const box = $("#lines");
  box.textContent = "";
  const isPlain = !lines.length && data.plain.length > 0;
  $("#lyrics").classList.toggle("plain", isPlain);
  $("#lyrics").scrollTop = 0;
  resetTranslation(isPlain ? data.plain : lines.map((line) => line.text));
  box.append(...(isPlain ? texts.map(plainRow) : lines.map(lineRow)));
  setText("#word-sync", lines.length ? (data.exact ? "Word by word" : "Approximate timing") : "");
  if (texts.length) {
    stay();
    setText("#lyrics-note", "");
  } else message(data.instrumental ? "Instrumental" : "No lyrics found for this song");
  markSaved();
  highlight();
  keepTranslating();
}

function translationRow(text) {
  const row = element("small", "", "");
  row.append(...text.split(/\s+/).map((word) => element("span", "", `${word} `)));
  return row;
}

/** The button shows what was asked for, the lines what has arrived; it is dimmed in between. */
function showTranslation() {
  $("#translate").setAttribute("aria-pressed", String(wantsTranslation));
  $("#translate").setAttribute("aria-busy", String(pendingSongs.has(shownSong)));
  const isShown = wantsTranslation && isTranslated;
  $("#lines").classList.toggle("bilingual", isShown);
  $("#translated-from").hidden = !isShown;
  active = -2; // Line heights changed, so center again.
}

/** A new song has no translation yet; the on/off choice is kept. */
function resetTranslation(newTexts) {
  texts = newTexts;
  isTranslated = false;
  wordMap = {};
  $("#translate").hidden = !texts.length;
  showTranslation();
}

function addTranslations(translations) {
  const rows = $("#lines").children;
  texts.forEach((text, index) => {
    if (translations[text]) rows[index].append(translationRow(translations[text]));
  });
}

async function translate(isManual) {
  const song = shownSong;
  if (pendingSongs.has(song)) return;
  pendingSongs.add(song);
  showTranslation();
  try {
    const response = await fetch("/api/lyrics/translation");
    if (!response.ok) throw new Error(await response.text());
    const { title, translations, words, source } = await response.json();
    if (song !== shownSong || song !== mediaSong()) return;
    if (!song.startsWith(`${title}\n`)) return; // The reply is already for the next song.
    if (isManual && !Object.keys(translations).length) toast("Nothing to translate");
    addTranslations(translations);
    wordMap = words;
    setText("#translated-from", source || "");
    isTranslated = true;
  } catch (error) {
    if (song !== shownSong) return;
    if (isManual) wantsTranslation = false;
    toast(`No translation: ${error.message}`);
  } finally {
    pendingSongs.delete(song);
    showTranslation();
  }
}

function toggleTranslation() {
  wantsTranslation = !wantsTranslation;
  showTranslation();
  if (wantsTranslation && !isTranslated) translate(true);
}

/** Translates new songs while translation is on. Skipped songs do not use up the DeepL quota. */
function keepTranslating() {
  const song = shownSong;
  clearTimeout(translationTimer);
  translationTimer = setTimeout(() => {
    const isWaiting = wantsTranslation && !isTranslated && texts.length > 0;
    if (isWaiting && isOpen && song === shownSong) translate(false);
  }, SKIP_MS);
}

async function load() {
  const song = mediaSong();
  if (!isOpen || song === shownSong) return;
  shownSong = song;
  stopBrowsing();
  if (!song) return message("Nothing is playing");
  message("Looking for lyrics");
  try {
    const response = await fetch("/api/lyrics");
    if (!response.ok) throw new Error(await response.text());
    const data = await response.json();
    if (song === mediaSong()) draw(data);
  } catch (error) {
    if (song !== shownSong) return;
    shownSong = ""; // Try again when the screen is reopened.
    message("Could not reach the lyrics service");
  }
}

export function startLyrics() {
  onSong(load);
  onWords(markSaved);
  $("#lines").addEventListener("click", tapWord);
  $("#translate").addEventListener("click", toggleTranslation);
  watchBrowsing();
  $("#player").addEventListener("touchstart", restartLeaving, { passive: true });
  onScreen("player", () => {
    isOpen = true;
    if (!texts.length) leaveLater();
    loadWords();
    load();
    keepTranslating();
    const timer = setInterval(highlight, TICK_MS);
    return () => {
      isOpen = false;
      stay();
      stopBrowsing();
      clearInterval(timer);
    };
  });
}
