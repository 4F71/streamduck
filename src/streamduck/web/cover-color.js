/** Picks the dominant colors of the album cover for the glow and the accent color. */
import { showGlow } from "/static/glow.js";

const SIZE = 32;
const HUE_STEP = 15;
const MAX_COLORS = 3;
const MIN_CHROMA = 0.035; // Paler pixels count as gray.
const MIN_LIGHT = 0.2; // The hue of near-black pixels is unreliable.
const MIN_WEIGHT = 1.6; // Colors with less weight on the cover are left out.
const HUE_GAP = 28; // Minimum distance between picked hues, in degrees.
const GLOW_CHROMA = [0.075, 0.15];
const GLOW_LIGHTS = [0.48, 0.44, 0.47, 0.41]; // Dark enough for white text on top.
const ACCENT_LIGHT = 0.84;
const ACCENT_CHROMA = 0.1;
const GRAY_GLOW = ["#64676b", "#4f5256", "#6c6e72", "#575a5e"];
const GRAY_ACCENT = "#f2f2f0";

const clamp = (value, [low, high]) => Math.max(low, Math.min(high, value));
const toLinear = (value) => (value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4);
const toGamma = (value) => (value <= 0.0031308 ? 12.92 * value : 1.055 * value ** (1 / 2.4) - 0.055);
const gap = (first, second) => Math.abs(((first - second + 540) % 360) - 180);

/** Converts an sRGB pixel to OKLab, where hue and chroma match what the eye sees. */
function toLab(red, green, blue) {
  const [r, g, b] = [red, green, blue].map((value) => toLinear(value / 255));
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  return {
    light: 0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    a: 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
    b: 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s,
  };
}

/** Returns hex because WebView 80 does not support `oklch()`. */
function toHex(light, chroma, hue) {
  const angle = (hue * Math.PI) / 180;
  const [a, b] = [chroma * Math.cos(angle), chroma * Math.sin(angle)];
  const l = (light + 0.3963377774 * a + 0.2158037573 * b) ** 3;
  const m = (light - 0.1055613458 * a - 0.0638541728 * b) ** 3;
  const s = (light - 0.0894841775 * a - 1.291485548 * b) ** 3;
  const channels = [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ];
  const byte = (value) => Math.round(255 * toGamma(clamp(value, [0, 1])));
  return `#${channels.map((value) => byte(value).toString(16).padStart(2, "0")).join("")}`;
}

/** Colored pixels vote with their chroma; the strongest hues that are far enough apart win. */
export function coverHues(pixels) {
  const bins = Array.from({ length: 360 / HUE_STEP }, () => ({ weight: 0, a: 0, b: 0 }));
  for (let index = 0; index < pixels.length; index += 4) {
    const { light, a, b } = toLab(pixels[index], pixels[index + 1], pixels[index + 2]);
    const chroma = Math.hypot(a, b);
    if (chroma < MIN_CHROMA || light < MIN_LIGHT) continue;
    const hue = ((Math.atan2(b, a) * 180) / Math.PI + 360) % 360;
    const bin = bins[Math.floor(hue / HUE_STEP) % bins.length];
    bin.weight += chroma;
    bin.a += chroma * a;
    bin.b += chroma * b;
  }
  const strong = bins.filter(({ weight }) => weight >= MIN_WEIGHT).sort((first, next) => next.weight - first.weight);
  const found = [];
  for (const { weight, a, b } of strong) {
    const hue = ((Math.atan2(b, a) * 180) / Math.PI + 360) % 360;
    if (found.length < MAX_COLORS && found.every((color) => gap(color.hue, hue) > HUE_GAP)) {
      found.push({ hue, chroma: clamp(Math.hypot(a, b) / weight, GLOW_CHROMA) });
    }
  }
  return found;
}

function apply(hues) {
  const [main] = hues;
  const accent = main ? toHex(ACCENT_LIGHT, Math.min(main.chroma, ACCENT_CHROMA), main.hue) : GRAY_ACCENT;
  document.documentElement.style.setProperty("--song", accent);
  if (!main) return showGlow(GRAY_GLOW);
  const pick = (index) => hues[(index % MAX_COLORS) % hues.length];
  return showGlow(GLOW_LIGHTS.map((light, index) => toHex(light, pick(index).chroma, pick(index).hue)));
}

export const resetColors = () => apply([]);

export function useCover(image) {
  const canvas = document.createElement("canvas");
  canvas.width = SIZE;
  canvas.height = SIZE;
  const context = canvas.getContext("2d");
  context.drawImage(image, 0, 0, SIZE, SIZE);
  apply(coverHues(context.getImageData(0, 0, SIZE, SIZE).data));
}
