// Dates as the people using the app see them (the phone's local time, which is India time for this business).
// Never derive a calendar day from toISOString(): that is the UTC day, which is "yesterday" between
// 00:00 and 05:30 in India.

const pad = n => String(n).padStart(2, '0');

// YYYY-MM-DD of a Date in local time.
export function ymd(date = new Date()) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

// Today's local calendar date, YYYY-MM-DD.
export const todayLocal = () => ymd(new Date());

// The local calendar day of a stored value: plain "YYYY-MM-DD" dates are returned as they are; timestamps
// ("2026-12-23T20:30:00.000Z") are converted to the local day ("2026-12-24" in India). "" when unreadable.
export function localDateOf(value) {
  const text = String(value || '').trim();
  if (!text) return '';
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) return text;
  const d = new Date(text);
  if (Number.isNaN(d.getTime())) return /^\d{4}-\d{2}-\d{2}/.test(text) ? text.slice(0, 10) : '';
  return ymd(d);
}

// A "YYYY-MM-DD" string as a Date at LOCAL midnight (new Date('YYYY-MM-DD') would be UTC midnight).
export function parseLocalDate(value) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(value || ''));
  if (!m) return null;
  return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
}

// The local day N days before today, YYYY-MM-DD.
export function daysAgoLocal(n) {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return ymd(d);
}
