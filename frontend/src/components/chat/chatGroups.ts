import { formatDate, getTimezone } from "../../lib/datetime";
import { t } from "../../lib/i18n";

type DateInput = string | number | Date | null | undefined;

function parseDate(value: DateInput): Date | null {
  if (value == null || value === "") return null;
  if (value instanceof Date) {
    return Number.isNaN(value.getTime()) ? null : value;
  }
  if (typeof value === "number") {
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? null : date;
  }
  const text = value.trim();
  if (!text) return null;
  const hasZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(text);
  let normalized = text;
  if (!hasZone) {
    if (/^\d{4}-\d{2}-\d{2}$/.test(normalized)) {
      normalized = `${normalized}T00:00:00Z`;
    } else if (/^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/.test(normalized)) {
      normalized = `${normalized.replace(" ", "T")}Z`;
    }
  }
  const date = new Date(normalized);
  return Number.isNaN(date.getTime()) ? null : date;
}

function resolveLocale(): string | undefined {
  if (typeof document !== "undefined" && document.documentElement.lang) {
    return document.documentElement.lang;
  }
  if (typeof navigator !== "undefined" && navigator.language) {
    return navigator.language;
  }
  return undefined;
}

function formatDayKey(date: Date): string {
  try {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: getTimezone(),
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).formatToParts(date);
    const values: Record<string, string> = {};
    for (const part of parts) {
      if (part.type !== "literal") values[part.type] = part.value;
    }
    return `${values.year}-${values.month}-${values.day}`;
  } catch {
    return date.toISOString().slice(0, 10);
  }
}

export function messageDayKey(value: DateInput): string {
  const date = parseDate(value);
  return date ? formatDayKey(date) : "";
}

export function isSameMessageDay(left: DateInput, right: DateInput): boolean {
  const key = messageDayKey(left);
  return key !== "" && key === messageDayKey(right);
}

export function messageDayLabel(value: DateInput): string {
  const key = messageDayKey(value);
  if (!key) return "";
  const now = new Date();
  const today = formatDayKey(now);
  const yesterday = formatDayKey(new Date(now.getTime() - 86_400_000));
  if (key === today) return t("chat.today");
  if (key === yesterday) return t("chat.yesterday");
  return formatDate(value, "");
}

export function formatMessageTime(value: DateInput): string {
  const date = parseDate(value);
  if (!date) return "";
  try {
    return new Intl.DateTimeFormat(resolveLocale(), {
      hour: "2-digit",
      minute: "2-digit",
      timeZone: getTimezone(),
    }).format(date);
  } catch {
    return new Intl.DateTimeFormat(undefined, {
      hour: "2-digit",
      minute: "2-digit",
    }).format(date);
  }
}
