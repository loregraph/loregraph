const minute = 60_000;
const hour = 60 * minute;
const day = 24 * hour;
const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" });
const exactFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
const relativeFormat = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });

/** Recent times read as "2 hours ago"; anything older than a week, or in the future, as a date. */
export function describeTime(value: string, now = Date.now()) {
  const time = new Date(value);
  const elapsed = now - time.getTime();
  if (elapsed < 0 || elapsed >= 7 * day) return dateFormat.format(time);
  if (elapsed < minute) return "just now";
  if (elapsed < hour) return relativeFormat.format(-Math.floor(elapsed / minute), "minute");
  if (elapsed < day) return relativeFormat.format(-Math.floor(elapsed / hour), "hour");
  return relativeFormat.format(-Math.floor(elapsed / day), "day");
}

export function Time({ value }: { value: string }) {
  return <time dateTime={value} title={exactFormat.format(new Date(value))}>{describeTime(value)}</time>;
}
