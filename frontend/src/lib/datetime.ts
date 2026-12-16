const FALLBACK_TIMEZONE = "UTC";
const FALLBACK_LOCALE = "en-US";

let timezone = FALLBACK_TIMEZONE;

export function getTimezone(): string {
  return timezone;
}

export function setTimezone(value?: string | null): string {
  timezone = normalizeTimezone(value);
  return timezone;
}

function normalizeTimezone(value?: string | null): string {
  if (typeof value !== "string") return FALLBACK_TIMEZONE;
  const candidate = value.trim();
  if (!candidate) return FALLBACK_TIMEZONE;
  try {
    new Intl.DateTimeFormat(FALLBACK_LOCALE, { timeZone: candidate }).format(0);
    return candidate;
  } catch {
    return FALLBACK_TIMEZONE;
  }
}

function resolveLocale(): string {
  const candidates: string[] = [];
  if (typeof document !== "undefined" && document.documentElement.lang) {
    candidates.push(document.documentElement.lang);
  }
  if (typeof navigator !== "undefined" && navigator.language) {
    candidates.push(navigator.language);
  }
  candidates.push(FALLBACK_LOCALE);
  for (const candidate of candidates) {
    try {
      new Intl.DateTimeFormat(candidate).format(0);
      return candidate;
    } catch {
      /* try the next locale */
    }
  }
  return FALLBACK_LOCALE;
}

function parseDate(value: string | number | Date | null | undefined): Date | null {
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

function format(
  value: string | number | Date | null | undefined,
  options: Intl.DateTimeFormatOptions,
  fallback: string,
): string {
  const date = parseDate(value);
  if (!date) return fallback;
  try {
    return new Intl.DateTimeFormat(resolveLocale(), {
      ...options,
      timeZone: timezone,
    }).format(date);
  } catch {
    timezone = FALLBACK_TIMEZONE;
    try {
      return new Intl.DateTimeFormat(FALLBACK_LOCALE, {
        ...options,
        timeZone: FALLBACK_TIMEZONE,
      }).format(date);
    } catch {
      return date.toISOString();
    }
  }
}

export function formatDateTime(
  value: string | number | Date | null | undefined,
  fallback = "",
): string {
  return format(
    value,
    {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    },
    fallback,
  );
}

export function formatTime(
  value: string | number | Date | null | undefined,
  fallback = "",
): string {
  return format(
    value,
    { hour: "2-digit", minute: "2-digit", second: "2-digit" },
    fallback,
  );
}

export function formatDate(
  value: string | number | Date | null | undefined,
  fallback = "",
): string {
  return format(
    value,
    {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    },
    fallback,
  );
}
