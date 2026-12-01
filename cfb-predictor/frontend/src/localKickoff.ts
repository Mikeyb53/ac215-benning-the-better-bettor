export function localDay(value: string) {
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return "Kickoff date unavailable";
  return date.toLocaleDateString(undefined, { weekday: "long", year: "numeric", month: "long", day: "numeric" });
}

export function localTime(value: string) {
  const date = new Date(value);
  return Number.isFinite(date.getTime())
    ? date.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit", timeZoneName: "short" })
    : "Kickoff time unavailable";
}
