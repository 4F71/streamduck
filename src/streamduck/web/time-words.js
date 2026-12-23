const ONES = [
  "", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
  "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
];

const minuteWords = (value) => {
  if (value === 15) return "quarter";
  if (value < 20) return ONES[value];
  return ["twenty", ONES[value - 20]].filter(Boolean).join("-");
};

/** 14:40 -> "twenty to three" */
export function timeWords(hours, minutes) {
  const hour = ONES[hours % 12 || 12];
  const next = ONES[(hours + 1) % 12 || 12];
  if (minutes === 0) return `${hour} o'clock`;
  if (minutes === 30) return `half past ${hour}`;
  if (minutes < 30) return `${minuteWords(minutes)} past ${hour}`;
  return `${minuteWords(60 - minutes)} to ${next}`;
}
