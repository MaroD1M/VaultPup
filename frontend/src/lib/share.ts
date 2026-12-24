import type {
  CollectionLink,
  CollectionStatus,
  ShareLink,
  ShareStatus,
} from "./api";

export function shareStatus(
  link: Pick<ShareLink, "status" | "expires_at">,
): ShareStatus {
  if (link.status === "active" || link.status === "expired") return link.status;
  if (!link.expires_at) return "active";
  const expires = new Date(link.expires_at).getTime();
  return Number.isFinite(expires) && expires > Date.now() ? "active" : "expired";
}

export function shareUrl(token: string): string {
  return `${window.location.origin}/s/${token}`;
}

export function collectionUrl(token: string): string {
  return `${window.location.origin}/c/${token}`;
}

export function collectionStatus(
  link: Pick<
    CollectionLink,
    | "status"
    | "enabled"
    | "expires_at"
    | "submission_count"
    | "max_submissions"
    | "submitted_bytes"
    | "max_total_mb"
  >,
): CollectionStatus {
  if (
    link.status === "active" ||
    link.status === "expired" ||
    link.status === "paused" ||
    link.status === "full"
  ) {
    return link.status;
  }
  if (link.expires_at) {
    const expires = new Date(link.expires_at).getTime();
    if (Number.isFinite(expires) && expires <= Date.now()) return "expired";
  }
  if (link.enabled === false) return "paused";
  if (
    link.max_submissions != null &&
    link.max_submissions > 0 &&
    (link.submission_count ?? 0) >= link.max_submissions
  ) {
    return "full";
  }
  if (
    link.max_total_mb != null &&
    link.max_total_mb > 0 &&
    (link.submitted_bytes ?? 0) >= link.max_total_mb * 1024 * 1024
  ) {
    return "full";
  }
  return "active";
}
