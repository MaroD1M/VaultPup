export interface Profile {
  id: number | null;
  username: string | null;
  display_name: string | null;
  avatar_url: string | null;
  avatar_version: number;
  is_admin: boolean;
}

export interface Me extends Profile {
  onboarded: boolean;
  timezone: string;
  mask_all_media: boolean;
  language: "zh" | "en";
}

export interface AppearanceState {
  configured: boolean;
  wallpaper: string;
  accent: string;
  density: string;
  blur: number;
  opacity: number;
  dim: number;
  fit: string;
  custom_url: string;
  wallpaper_id?: string;
}

export interface AppearanceWallpaper {
  id: string;
  url: string;
  size_bytes: number;
  created_at: string | null;
  active: boolean;
}

export interface AppearanceWallpaperList {
  items: AppearanceWallpaper[];
  active_id: string | null;
}

export interface Tag {
  id: number;
  name: string;
  color: string | null;
}

export interface Folder {
  id: number;
  name: string;
  parent_id: number | null;
  created_at: string | null;
  message_count: number;
}

export interface ListResult<T> {
  items: T[];
  has_more?: boolean;
  next_cursor?: number | null;
  next_offset?: number | null;
}

export interface JobItem {
  id: number;
  type: string;
  status: string;
  priority: number;
  attempts: number;
  max_attempts: number;
  last_error: string | null;
  next_run_at: string | null;
  queue_position?: number | null;
  media_id?: number | null;
  message_id?: number | null;
  kind?: string | null;
  started_at: string | null;
  created_at: string | null;
  updated_at: string | null;
  duration_ms: number | null;
}

export interface JobTypeStats {
  count: number;
  by_status?: Record<string, number>;
  avg_duration_ms: number | null;
}

export interface JobStats {
  by_status?: Record<string, number>;
  by_type?: Record<string, JobTypeStats> | JobTypeStats[];
  total?: number;
  [key: string]: unknown;
}

export interface JobsResult {
  items: JobItem[];
  stats: JobStats;
  total: number;
  next_offset: number | null;
}

export interface JobsQuery {
  status?: string;
  type?: string;
  limit?: number;
  offset?: number;
  failed_first?: boolean;
}

export interface SavedSearch {
  id: number;
  name: string;
  query: string;
  filters: Record<string, unknown>;
  created_at: string | null;
  updated_at: string | null;
}

export interface SourceChat {
  tg_chat_id: number;
  message_count: number;
  last_date: string | null;
  last_text: string | null;
  last_caption: string | null;
  last_content_type: string | null;
  last_sender_name: string | null;
  type: string;
  title: string;
  username: string | null;
  pinned?: boolean;
  pinned_at?: string | null;
  sort_order?: number | null;
}

export interface SearchOptions {
  limit?: number;
  offset?: number;
  scope?: "all" | "source" | "local";
  type?: string;
  chatId?: number;
  dateFrom?: string;
  dateTo?: string;
  sender?: string;
  tagId?: number;
  folderId?: number;
  hasMedia?: boolean;
}

export interface SearchResult<T = any> {
  items: T[];
  query: string;
  next_offset: number | null;
  warnings?: string[];
}

export interface AuditItem {
  id: number;
  action: string;
  actor: string | null;
  target: string | null;
  detail: string | null;
  created_at: string | null;
}

export interface AuditQuery {
  q?: string;
  action?: string;
  actor?: string;
  category?: string;
  since?: string;
  until?: string;
  limit?: number;
  offset?: number;
}

export interface AuditPage {
  items: AuditItem[];
  total: number;
  next_offset: number | null;
}

export interface SecurityEventItem {
  id: number;
  kind: string;
  tg_user_id: number | null;
  tg_chat_id: number | null;
  username: string | null;
  display_name: string | null;
  event_type: string;
  event_types: string[];
  command_name: string | null;
  content_type: string | null;
  media_count: number;
  size_bytes: number;
  text_length: number;
  risk_flags: string[];
  status: string;
  count: number;
  first_seen: string | null;
  last_seen: string | null;
  avatar_kind: "user" | "chat";
  avatar_id: number | null;
  target_id: number | null;
}

export interface SecurityQuery {
  status?: string;
  event_type?: string;
  q?: string;
  days?: number;
  limit?: number;
  offset?: number;
}

export interface SecurityStatusSummary {
  sources: number;
  events: number;
}

export interface SecuritySummary {
  total_sources: number;
  observed_sources: number;
  observed_events: number;
  risk_sources: number;
  by_status: Record<string, SecurityStatusSummary>;
}

export interface SecurityPage {
  items: SecurityEventItem[];
  total: number;
  next_offset: number | null;
  summary: SecuritySummary;
}

function securityQueryString(query: SecurityQuery = {}): string {
  const params = new URLSearchParams();
  if (query.status && query.status !== "all") params.set("status", query.status);
  if (query.event_type && query.event_type !== "all")
    params.set("event_type", query.event_type);
  if (query.q?.trim()) params.set("q", query.q.trim());
  if (query.days != null) params.set("days", String(query.days));
  if (query.limit != null) params.set("limit", String(query.limit));
  if (query.offset != null) params.set("offset", String(query.offset));
  return params.toString();
}

function auditQueryString(query: AuditQuery = {}): string {
  const params = new URLSearchParams();
  if (query.q?.trim()) params.set("q", query.q.trim());
  if (query.action && query.action !== "all") params.set("action", query.action);
  if (query.actor?.trim()) params.set("actor", query.actor.trim());
  if (query.category && query.category !== "all") params.set("category", query.category);
  if (query.since) params.set("since", query.since);
  if (query.until) params.set("until", query.until);
  if (query.limit != null) params.set("limit", String(query.limit));
  if (query.offset != null) params.set("offset", String(query.offset));
  return params.toString();
}

export interface ReminderMessage {
  id: number;
  date: string | null;
  text: string | null;
  caption: string | null;
  message_link: string | null;
}

export interface Reminder {
  id: number;
  message_id: number;
  remind_at: string;
  sent_at: string | null;
  created_at: string;
  message: ReminderMessage | null;
}

export type ShareScope = "message" | "folder" | "local_message";
export type ShareStatus = "active" | "expired";

export interface SharePreview {
  content_type?: string | null;
  text?: string | null;
  sender_name?: string | null;
  author?: string | null;
  date?: string | null;
  attachment_count?: number | null;
  thread_id?: number | null;
  name?: string | null;
  message_count?: number | null;
}

export interface ShareLink {
  token: string;
  scope_type: ShareScope;
  scope_id: number;
  expires_at: string | null;
  created_at?: string | null;
  password_protected?: boolean;
  view_count?: number;
  last_viewed_at?: string | null;
  status?: ShareStatus;
  source_available?: boolean;
  preview?: SharePreview | null;
}

export interface ShareSummary {
  total: number;
  active: number;
  expired: number;
  views: number;
}

export interface ShareListResult extends ListResult<ShareLink> {
  summary?: ShareSummary;
}

export type CollectionStatus = "active" | "expired" | "paused" | "full";

export interface CollectionLink {
  token: string;
  thread_id: number;
  thread_title?: string | null;
  title?: string | null;
  hint?: string | null;
  password_protected?: boolean;
  expires_at?: string | null;
  created_at?: string | null;
  enabled?: boolean;
  status?: CollectionStatus;
  allow_nickname?: boolean;
  max_submissions?: number | null;
  max_total_mb?: number | null;
  submission_count?: number;
  submitted_bytes?: number;
  last_submitted_at?: string | null;
}

export interface CollectionSummary {
  total: number;
  active: number;
  submissions: number;
}

export interface CollectionListResult extends ListResult<CollectionLink> {
  summary?: CollectionSummary;
}

export interface PublicCollection {
  title?: string | null;
  hint?: string | null;
  password_protected: boolean;
  expires_at?: string | null;
  allow_nickname: boolean;
  max_files: number;
  max_file_mb: number;
  max_total_mb: number;
  remaining_submissions?: number | null;
  remaining_bytes?: number | null;
}

export interface CollectionSubmissionResult {
  ok: boolean;
  id: number;
  created_at?: string | null;
}

export interface MessageEntity {
  type: string;
  offset: number;
  length: number;
  url?: string;
  language?: string;
  custom_emoji_id?: string;
  user_id?: number;
}

export interface PublicMedia {
  id: number;
  kind: string;
  status: string;
  has_spoiler: boolean;
  width: number | null;
  height: number | null;
  duration: number | null;
  mime: string | null;
  file_name: string | null;
  size_bytes: number | null;
  sticker_format: string | null;
  has_thumb: boolean;
  url: string;
  thumb_url: string;
}



export interface LocalThreadAttachment {
  id: number;
  file_name: string | null;
  mime: string | null;
  size_bytes: number | null;
  url: string;
  thumb_url: string | null;
}

export interface LocalThreadMessage {
  id: number;
  thread_id: number;
  reply_to_id: number | null;
  reply_snapshot: string | null;
  author: string | null;
  author_user_id: number | null;
  author_display_name: string | null;
  author_avatar_url: string | null;
  origin?: "local" | "collection";
  text: string | null;
  created_at: string | null;
  updated_at: string | null;
  attachments: LocalThreadAttachment[];
}

export interface LocalThread {
  id: number;
  title: string;
  created_at: string | null;
  updated_at: string | null;
  message_count: number;
  last_message_at: string | null;
  pinned?: boolean;
  pinned_at?: string | null;
  sort_order?: number | null;
}

export type ConversationKind = "local" | "source";

export interface LocalAttachment {
  id: number;
  file_name: string | null;
  mime: string | null;
  size_bytes: number | null;
  url: string;
}

export interface LocalReply {
  id: number;
  message_id: number;
  author: string | null;
  author_user_id: number | null;
  author_display_name: string | null;
  author_avatar_url: string | null;
  text: string | null;
  created_at: string | null;
  attachments: LocalAttachment[];
}

export interface LocalTrashItem {
  kind: "local_message" | "local_reply" | "local_thread";
  id: number;
  deleted_at: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  text?: string | null;
  author?: string | null;
  origin?: "local" | "collection";
  thread_id?: number;
  thread_title?: string;
  title?: string;
  message_id?: number;
  message_text?: string | null;
  attachment_count?: number;
  message_count?: number;
}

export interface PublicMessage {
  id: number;
  tg_chat_id: number;
  content_type: string;
  text: string | null;
  caption: string | null;
  date: string | null;
  sender_name: string | null;
  forward_kind: string;
  forward_name: string | null;
  message_link: string | null;
  media: PublicMedia[];
  entities?: MessageEntity[];
  caption_entities?: MessageEntity[];
  media_group_id?: string | null;
  reply_to_message_id?: number | null;
  quote_text?: string | null;
  message_thread_id?: number | null;
  is_topic_message?: boolean;
  local_edited_at?: string | null;
  local_edited_by?: string | null;
  has_original?: boolean;
}

export interface PublicShare {
  scope_type: ShareScope;
  scope_id: number;
  expires_at: string | null;
  messages: PublicMessage[];
}

export interface StorageInfo {
  data_dir: string;
  db_bytes: number;
  media_bytes: number;
  media_count: number;
  backups_count: number;
  backups_bytes: number;
  disk_total?: number;
  disk_free?: number;
  disk?: { total: number; free: number; used?: number } | null;
}

export interface OverviewTotals {
  messages: number;
  media: number;
  sources: number;
}

export interface OverviewToday {
  messages: number;
  media: number;
}

export interface OverviewStorage {
  db_bytes: number;
  media_bytes: number;
  media_files: number;
  backups_bytes: number;
  backups_count: number;
  disk_total: number | null;
  disk_free: number | null;
}

export interface OverviewAccess {
  pending: number;
  mode: string;
}

export interface OverviewJobs {
  pending: number;
  running: number;
  done: number;
  failed: number;
  total: number;
}

export interface OverviewBot {
  configured: boolean;
  running: boolean;
  mode: string;
  download_limit_mb: number | null;
}

export interface OverviewBackup {
  last_success_at: string | null;
  last_error: string | null;
  count: number;
  bytes: number;
}

export interface OverviewRecentMessage {
  id: number;
  tg_chat_id: number;
  content_type: string;
  text: string | null;
  caption: string | null;
  date: string | null;
  sender_name: string | null;
}

export interface OverviewTopSource {
  tg_chat_id: number;
  title: string;
  message_count: number;
  media_count: number;
  media_bytes: number;
  last_date: string | null;
}

export interface Overview {
  totals: OverviewTotals;
  today: OverviewToday;
  storage: OverviewStorage;
  access: OverviewAccess;
  jobs: OverviewJobs;
  bot: OverviewBot;
  backup: OverviewBackup;
  recent_messages: OverviewRecentMessage[];
  top_sources: OverviewTopSource[];
}

export interface TrashPurgeResult {
  retention_days: number;
  dry_run: boolean;
  candidates: number;
  purged: number;
  failed: number;
  local_candidates?: number;
  local_purged?: number;
  deleted_files: number;
  failed_files: number;
  share_links: number;
}

export interface AboutInfo {
  version: string;
  license: string;
  python: string;
  sqlite_version?: string;
  sqlite?: string;
  db_path: string;
}

export interface LogsQuery {
  source: string;
  lines?: number;
  keyword?: string;
  level?: string;
}

export interface LogsResult {
  source: string;
  lines: number;
  content: string;
  matched: number;
  returned: number;
  truncated: boolean;
  keyword?: string;
  level?: string | null;
}

export interface BackupItem {
  name: string;
  size_bytes?: number;
  size?: number;
  mtime: number | string | null;
  encrypted?: boolean;
}

export interface BackupsResult {
  items: BackupItem[];
  last_backup_at?: string | null;
  last_backup_error?: string | null;
}

export interface BackupVerifyResult {
  ok: boolean;
  name: string;
  archive?: string;
  members: number;
  integrity: string;
  format?: string | null;
  format_version?: number | null;
  app_version?: string | null;
  created_at?: string | null;
  encrypted?: boolean;
}

export interface BackupPreflightResult {
  ok: boolean;
  name: string;
  archive: string;
  size: number;
  encrypted: boolean;
  verify: BackupVerifyResult | null;
  verify_ok: boolean;
  verify_error: string | null;
  conflicts: string[];
  conflict_count: number;
  disk?: { total: number; free: number; used?: number } | null;
  disk_free: number | null;
  hot_restore_blockers: string[];
  can_restore: boolean;
}

export type RestoreState =
  | "idle"
  | "stop"
  | "staging"
  | "verify"
  | "restore"
  | "done"
  | "error";

export interface RestoreStatus {
  state: RestoreState;
  name: string | null;
  error: string | null;
  started_at: string | null;
  updated_at: string | null;
}

export interface CreateBackupResult {
  ok: boolean;
  path: string;
  name: string;
  size: number;
  size_bytes?: number;
  encrypted?: boolean;
}

export interface RestoreBackupResult {
  ok: boolean;
  name: string;
  archive: string;
  target: string;
  db: string;
  media_restored: boolean;
  key_restored: boolean;
  safety_backup: string;
  safety_backup_name: string;
  integrity: string;
  encrypted?: boolean;
  maintenance_mode: boolean;
  requires_restart: boolean;
  message: string;
}

export interface SettingsExport {
  version?: string | number;
  exported_at?: string;
  settings: Record<string, unknown>;
}

export function normalizePublicBaseUrl(value: string | null | undefined): string {
  return (value || "").trim().replace(/\/+$/, "");
}

export function messageDeepLink(
  messageId: number,
  publicBaseUrl?: string | null,
): string {
  const base = normalizePublicBaseUrl(publicBaseUrl);
  return `${base}/m/${messageId}`;
}





const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);
const CSRF_COOKIE = "vaultpup_csrf";
const CSRF_HEADER = "X-CSRF-Token";

function readCookie(name: string): string | null {
  for (const part of document.cookie.split(";")) {
    const item = part.trim();
    const eq = item.indexOf("=");
    if (eq === -1) continue;
    if (item.slice(0, eq) === name) return decodeURIComponent(item.slice(eq + 1));
  }
  return null;
}

async function refreshCsrfToken(): Promise<string | null> {
  await fetch("/api/me", { credentials: "include" });
  return readCookie(CSRF_COOKIE);
}

async function send(path: string, init: RequestInit, token: string | null): Promise<Response> {
  const method = (init.method || "GET").toUpperCase();
  const headers = new Headers(init.headers);
  if (!headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (!SAFE_METHODS.has(method) && token) headers.set(CSRF_HEADER, token);
  return fetch(`/api${path}`, { credentials: "include", ...init, headers });
}

async function publicRequest<T = any>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const res = await fetch(`/api${path}`, { credentials: "omit", ...init });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = errorDetail(data, detail);
    } catch {
      /* ignore */
    }
    const err = new Error(detail) as Error & { status?: number };
    err.status = res.status;
    throw err;
  }
  return res.json() as Promise<T>;
}

async function requestForm<T = any>(
  path: string,
  form: FormData,
  method: "POST" | "PUT" | "PATCH" = "POST",
): Promise<T> {
  let token = readCookie(CSRF_COOKIE);
  if (!token) token = await refreshCsrfToken();
  const submit = () =>
    fetch(`/api${path}`, {
      method,
      body: form,
      credentials: "include",
      headers: token ? { [CSRF_HEADER]: token } : undefined,
    });
  let res = await submit();
  if (res.status === 403) {
    const fresh = await refreshCsrfToken();
    if (fresh && fresh !== token) {
      token = fresh;
      res = await submit();
    }
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = errorDetail(data, detail);
    } catch {
      /* ignore */
    }
    if (res.status === 401) handleUnauthorized(path);
    const err = new Error(detail) as Error & { status?: number };
    err.status = res.status;
    throw err;
  }
  return res.json() as Promise<T>;
}

async function request<T = any>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method || "GET").toUpperCase();
  const isWrite = !SAFE_METHODS.has(method);
  let token = isWrite ? readCookie(CSRF_COOKIE) : null;
  if (isWrite && !token) token = await refreshCsrfToken();

  let res = await send(path, init, token);
  if (isWrite && res.status === 403) {
    const fresh = await refreshCsrfToken();
    if (fresh && fresh !== token) res = await send(path, init, fresh);
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = errorDetail(data, detail);
    } catch {
      /* ignore */
    }
    if (res.status === 401) handleUnauthorized(path);
    const err = new Error(detail) as Error & { status?: number };
    err.status = res.status;
    throw err;
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

function logQueryString(
  query: LogsQuery | string,
  lines = 200,
  keyword = "",
  level = "",
): string {
  const value = typeof query === "string" ? { source: query, lines, keyword, level } : query;
  const params = new URLSearchParams({
    source: value.source,
    lines: String(value.lines ?? 200),
  });
  if (value.keyword) params.set("keyword", value.keyword);
  if (value.level) params.set("level", value.level);
  return params.toString();
}

export function errorDetail(data: any, fallback: string): string {
  const detail = data?.detail;
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail)) {
    const parts = detail
      .map((item: any) =>
        typeof item === "string" ? item : item?.msg ? String(item.msg) : JSON.stringify(item),
      )
      .filter(Boolean);
    if (parts.length) return parts.join("; ");
  } else if (detail && typeof detail === "object") {
    return detail.message || detail.msg || JSON.stringify(detail);
  }
  return fallback;
}

export function handleUnauthorized(path: string): void {
  if (
    path.startsWith("/login") ||
    path.startsWith("/setup") ||
    path.startsWith("/public/") ||
    typeof window === "undefined"
  ) {
    return;
  }
  window.dispatchEvent(new CustomEvent("vaultpup-auth-expired"));
}

async function sendBlob(path: string): Promise<Blob> {
  const res = await send(path, {}, null);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = errorDetail(data, detail);
    } catch {
      /* ignore */
    }
    if (res.status === 401) handleUnauthorized(path);
    throw new Error(detail);
  }
  return res.blob();
}

export const api = {
  me: () => request<Me>("/me"),
  login: (username: string, password: string) =>
    request("/login", { method: "POST", body: JSON.stringify({ username, password }) }),
  logout: () => request("/logout", { method: "POST" }),
  getAppearance: (): Promise<AppearanceState> => request("/appearance"),
  updateAppearance: (body: Record<string, unknown>): Promise<AppearanceState> =>
    request("/appearance", { method: "PUT", body: JSON.stringify(body) }),
  uploadAppearanceWallpaper: (file: File): Promise<AppearanceState> => {
    const form = new FormData();
    form.append("file", file);
    return requestForm("/appearance/wallpaper", form, "PUT");
  },
  listAppearanceWallpapers: (): Promise<AppearanceWallpaperList> =>
    request("/appearance/wallpapers"),
  selectAppearanceWallpaper: (id: string): Promise<AppearanceState> =>
    request(`/appearance/wallpapers/${encodeURIComponent(id)}/select`, {
      method: "POST",
    }),
  deleteAppearanceWallpaper: (id: string): Promise<AppearanceState & { ok: boolean }> =>
    request(`/appearance/wallpapers/${encodeURIComponent(id)}`, { method: "DELETE" }),
  updateProfile: (body: {
    username?: string;
    display_name?: string;
    current_password?: string;
  }): Promise<Profile> =>
    request("/me/profile", { method: "PATCH", body: JSON.stringify(body) }),
  changePassword: (body: {
    current_password: string;
    new_password: string;
    confirm_password: string;
  }): Promise<{ ok: boolean; profile: Profile }> =>
    request("/me/password", { method: "POST", body: JSON.stringify(body) }),
  uploadAvatar: (file: File): Promise<Profile> => {
    const form = new FormData();
    form.append("file", file);
    return requestForm("/me/avatar", form, "PUT");
  },
  deleteAvatar: (): Promise<Profile> =>
    request("/me/avatar", { method: "DELETE" }),
  getOverview: (): Promise<Overview> => request("/overview"),

  setupStatus: () => request("/setup/status"),
  setupVerify: (token: string) =>
    request("/setup/verify", { method: "POST", body: JSON.stringify({ token }) }),
  setupComplete: (body: Record<string, unknown>) =>
    request("/setup/complete", { method: "POST", body: JSON.stringify(body) }),

  listChats: (limit = 100): Promise<ListResult<SourceChat>> =>
    request(`/chats?limit=${limit}`),

  messages: (
    limit = 50,
    cursor?: number | null,
    chatId?: number | null,
    threadId?: number | null,
  ) => {
    const params = new URLSearchParams({ limit: String(limit) });
    if (cursor != null) params.set("cursor", String(cursor));
    if (chatId != null) params.set("chat_id", String(chatId));
    if (threadId != null) params.set("thread_id", String(threadId));
    return request(`/messages?${params.toString()}`);
  },

  lookupMessage: (chatId: number, tgId: number): Promise<{ id: number }> =>
    request(`/messages/lookup?chat_id=${chatId}&tg_id=${tgId}`),

  deleteMessage: (id: number): Promise<{ ok: boolean; soft_deleted: boolean }> =>
    request(`/messages/${id}`, { method: "DELETE" }),
  listTrash: (
    limit = 100,
    offset = 0,
    q = "",
  ): Promise<ListResult<PublicMessage & { deleted_at: string | null; kind?: "message" }>> => {
    const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (q.trim()) params.set("q", q.trim());
    return request(`/trash?${params.toString()}`);
  },
  restoreMessage: (id: number): Promise<{ ok: boolean }> =>
    request(`/messages/${id}/restore`, { method: "POST" }),
  purgeMessage: (id: number): Promise<{ ok: boolean; deleted_files: number }> =>
    request(`/messages/${id}/purge`, { method: "DELETE" }),

  bulkFavorite: (ids: number[], favorite = true): Promise<{ changed: number }> =>
    request("/messages/bulk/favorite", {
      method: "POST",
      body: JSON.stringify({ ids, favorite }),
    }),
  bulkTag: (ids: number[], tag: string): Promise<{ added: number }> =>
    request("/messages/bulk/tags", {
      method: "POST",
      body: JSON.stringify({ ids, tag }),
    }),
  bulkFolder: (ids: number[], folderId: number): Promise<{ added: number }> =>
    request("/messages/bulk/folders", {
      method: "POST",
      body: JSON.stringify({ ids, folder_id: folderId }),
    }),
  bulkDelete: (ids: number[]): Promise<{ deleted: number; deleted_files: number }> =>
    request("/messages/bulk/delete", {
      method: "POST",
      body: JSON.stringify({ ids }),
    }),
  bulkExport: async (ids: number[], format: "json" | "html" | "package" = "json"): Promise<Blob> => {
    let token = readCookie(CSRF_COOKIE);
    if (!token) token = await refreshCsrfToken();
    let res = await send(
      "/messages/bulk/export",
      { method: "POST", body: JSON.stringify({ ids, format }) },
      token,
    );
    if (res.status === 403) {
      const fresh = await refreshCsrfToken();
      if (fresh && fresh !== token) {
        res = await send(
          "/messages/bulk/export",
          { method: "POST", body: JSON.stringify({ ids, format }) },
          fresh,
        );
      }
    }
    if (!res.ok) {
      let detail = res.statusText;
      try {
        const data = await res.json();
        detail = errorDetail(data, detail);
      } catch {
        /* ignore */
      }
      if (res.status === 401) handleUnauthorized("/messages/bulk/export");
      throw new Error(detail);
    }
    return res.blob();
  },

  listSavedSearches: (): Promise<ListResult<SavedSearch>> =>
    request("/saved-searches"),
  createSavedSearch: (name: string, query: string, filters: Record<string, unknown>) =>
    request<SavedSearch>("/saved-searches", {
      method: "POST",
      body: JSON.stringify({ name, query, filters }),
    }),
  updateSavedSearch: (id: number, body: Record<string, unknown>) =>
    request<SavedSearch>(`/saved-searches/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteSavedSearch: (id: number) =>
    request<{ ok: boolean }>(`/saved-searches/${id}`, { method: "DELETE" }),

  search: (q: string, opts: SearchOptions = {}): Promise<SearchResult> => {
    const params = new URLSearchParams({
      q,
      limit: String(opts.limit ?? 50),
    });
    if (opts.offset != null) params.set("offset", String(opts.offset));
    if (opts.scope) params.set("scope", opts.scope);
    if (opts.type) params.set("type", opts.type);
    if (opts.chatId != null) params.set("chat_id", String(opts.chatId));
    if (opts.dateFrom) params.set("date_from", opts.dateFrom);
    if (opts.dateTo) params.set("date_to", opts.dateTo);
    if (opts.sender) params.set("sender", opts.sender);
    if (opts.tagId != null) params.set("tag_id", String(opts.tagId));
    if (opts.folderId != null) params.set("folder_id", String(opts.folderId));
    if (opts.hasMedia != null) params.set("has_media", String(opts.hasMedia));
    return request(`/search?${params.toString()}`);
  },

  getMessage: (id: number) => request(`/messages/${id}`),
  editMessageContent: (
    id: number,
    body: { text?: string | null; caption?: string | null },
  ): Promise<{ ok: boolean }> =>
    request(`/messages/${id}/content`, { method: "PATCH", body: JSON.stringify(body) }),
  revertMessageContent: (id: number): Promise<{ ok: boolean }> =>
    request(`/messages/${id}/revert`, { method: "POST" }),
  getMessageRevisions: (id: number): Promise<ListResult<any>> =>
    request(`/messages/${id}/revisions`),
  listLocalReplies: (id: number): Promise<ListResult<LocalReply>> =>
    request(`/messages/${id}/local-replies`),
  listLocalRepliesBatch: (ids: number[]): Promise<ListResult<LocalReply>> =>
    request(`/local-replies?message_ids=${encodeURIComponent(ids.join(","))}`),
  createLocalReply: (
    id: number,
    body: {
      text?: string;
      attachments?: Array<{ name: string; mime: string; data_base64: string }>;
    },
  ): Promise<LocalReply> =>
    request(`/messages/${id}/local-replies`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  createLocalReplyMultipart: (
    id: number,
    text: string,
    files: File[],
  ): Promise<LocalReply> => {
    const form = new FormData();
    form.append("text", text);
    for (const file of files) form.append("files", file, file.name);
    return requestForm(`/messages/${id}/local-replies/upload`, form);
  },
  deleteLocalReply: (replyId: number): Promise<{ ok: boolean }> =>
    request(`/local-replies/${replyId}`, { method: "DELETE" }),
  restoreLocalReply: (replyId: number): Promise<{ ok: boolean }> =>
    request(`/local-replies/${replyId}/restore`, { method: "POST" }),
  purgeLocalReply: (replyId: number): Promise<{ ok: boolean; deleted_files: number }> =>
    request(`/local-replies/${replyId}/purge`, { method: "DELETE" }),
  listLocalThreads: (): Promise<ListResult<LocalThread>> => request("/local-threads"),
  setConversationPinned: (
    kind: ConversationKind,
    refId: number | string,
    pinned: boolean,
  ): Promise<{ ok: boolean }> =>
    request(`/conversation-prefs/${kind}/${encodeURIComponent(String(refId))}`, {
      method: "PATCH",
      body: JSON.stringify({ pinned }),
    }),
  setConversationOrder: (
    kind: ConversationKind,
    ids: Array<number | string>,
    pinned: boolean,
  ): Promise<{ ok: boolean }> =>
    request(`/conversation-prefs/${kind}/order`, {
      method: "PUT",
      body: JSON.stringify({ ids, pinned }),
    }),
  resetConversationOrder: (kind: ConversationKind): Promise<{ ok: boolean }> =>
    request(`/conversation-prefs/${kind}/order`, { method: "DELETE" }),
  createLocalThread: (title: string): Promise<LocalThread> =>
    request("/local-threads", { method: "POST", body: JSON.stringify({ title }) }),
  updateLocalThread: (id: number, title: string): Promise<LocalThread> =>
    request(`/local-threads/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ title }),
    }),
  deleteLocalThread: (id: number): Promise<{ ok: boolean }> =>
    request(`/local-threads/${id}`, { method: "DELETE" }),
  restoreLocalThread: (id: number): Promise<{ ok: boolean }> =>
    request(`/local-threads/${id}/restore`, { method: "POST" }),
  purgeLocalThread: (id: number): Promise<{ ok: boolean; deleted_files: number }> =>
    request(`/local-threads/${id}/purge`, { method: "DELETE" }),
  listLocalThreadMessages: (
    id: number,
    q = "",
    beforeId?: number | null,
    limit = 200,
  ): Promise<ListResult<LocalThreadMessage>> => {
    const params = new URLSearchParams();
    if (q.trim()) params.set("q", q.trim());
    if (beforeId != null) params.set("before_id", String(beforeId));
    if (limit !== 200) params.set("limit", String(limit));
    const query = params.toString() ? `?${params.toString()}` : "";
    return request(`/local-threads/${id}/messages${query}`);
  },
  createLocalThreadMessage: (
    id: number,
    text: string,
    files: File[],
    replyToId?: number | null,
  ): Promise<LocalThreadMessage> => {
    const form = new FormData();
    form.append("text", text);
    if (replyToId) form.append("reply_to_id", String(replyToId));
    for (const file of files) form.append("files", file, file.name);
    return requestForm(`/local-threads/${id}/messages/upload`, form);
  },
  updateLocalThreadMessage: (id: number, text: string): Promise<LocalThreadMessage> =>
    request(`/local-messages/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ text }),
    }),
  addLocalThreadMessageFiles: (id: number, files: File[]): Promise<LocalThreadMessage> => {
    const form = new FormData();
    for (const file of files) form.append("files", file);
    return requestForm(`/local-messages/${id}/attachments`, form);
  },
  deleteLocalThreadMessage: (id: number): Promise<{ ok: boolean }> =>
    request(`/local-messages/${id}`, { method: "DELETE" }),
  restoreLocalThreadMessage: (id: number): Promise<{ ok: boolean }> =>
    request(`/local-messages/${id}/restore`, { method: "POST" }),
  purgeLocalThreadMessage: (id: number): Promise<{ ok: boolean; deleted_files: number }> =>
    request(`/local-messages/${id}/purge`, { method: "DELETE" }),
  listLocalTrash: (
    limit = 200,
    offset = 0,
    kind = "",
    q = "",
  ): Promise<ListResult<LocalTrashItem>> => {
    const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (kind) params.set("kind", kind);
    if (q.trim()) params.set("q", q.trim());
    return request(`/trash/local?${params.toString()}`);
  },
  searchLocalMessages: (q: string, limit = 50): Promise<ListResult<LocalThreadMessage & { thread_title: string }>> =>
    request(`/local-search?q=${encodeURIComponent(q)}&limit=${limit}`),
  toggleFavorite: (id: number) =>
    request(`/messages/${id}/favorite`, { method: "POST" }),
  setMessageTags: (id: number, tags: string[]) =>
    request(`/messages/${id}/tags`, {
      method: "POST",
      body: JSON.stringify({ tags }),
    }),
  setNote: (id: number, body: string) =>
    request(`/messages/${id}/note`, {
      method: "PUT",
      body: JSON.stringify({ body }),
    }),

  listTags: () => request("/tags"),
  listFavorites: (limit = 200, offset = 0): Promise<ListResult<PublicMessage>> => {
    const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    return request(`/favorites?${params.toString()}`);
  },
  listFolders: () => request("/folders"),
  updateFolder: (
    folderId: number,
    body: { name?: string; parent_id?: number | null },
  ): Promise<Folder> =>
    request(`/folders/${folderId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  addToFolder: (folderId: number, ids: number[]) =>
    request(`/folders/${folderId}/messages`, {
      method: "POST",
      body: JSON.stringify({ message_ids: ids }),
    }),
  deleteFolder: (folderId: number): Promise<{ ok: boolean }> =>
    request(`/folders/${folderId}`, { method: "DELETE" }),

  listTagMessages: (tagId: number, limit = 50) =>
    request(`/tags/${tagId}/messages?limit=${limit}`),
  listFolderMessages: (folderId: number, limit = 50) =>
    request(`/folders/${folderId}/messages?limit=${limit}`),

  createReminder: (messageId: number, remindAt: string): Promise<Reminder> =>
    request(`/messages/${messageId}/reminder`, {
      method: "POST",
      body: JSON.stringify({ remind_at: remindAt }),
    }),
  listReminders: (status = "pending", limit = 100): Promise<ListResult<Reminder>> =>
    request(
      `/reminders?status=${encodeURIComponent(status)}&limit=${limit}`,
    ),
  deleteReminder: (id: number) =>
    request(`/reminders/${id}`, { method: "DELETE" }),
  bulkDeleteReminders: (ids: number[]): Promise<{ ok: boolean; deleted: number }> =>
    request("/reminders/bulk-delete", {
      method: "POST",
      body: JSON.stringify({ ids }),
    }),

  createShare: (
    scopeType: ShareScope,
    scopeId: number,
    expiresIn?: number | null,
    password?: string,
  ): Promise<ShareLink> => {
    const body: Record<string, unknown> = {
      scope_type: scopeType,
      scope_id: scopeId,
    };
    if (expiresIn != null) body.expires_in = expiresIn;
    if (password?.trim()) body.password = password.trim();
    return request("/share", { method: "POST", body: JSON.stringify(body) });
  },
  listShares: (): Promise<ShareListResult> => request("/share"),
  listCollections: (threadId?: number): Promise<CollectionListResult> =>
    request(`/collections${threadId != null ? `?thread_id=${threadId}` : ""}`),
  createCollection: (body: Record<string, unknown>): Promise<CollectionLink> =>
    request("/collections", { method: "POST", body: JSON.stringify(body) }),
  updateCollection: (token: string, enabled: boolean): Promise<CollectionLink> =>
    request(`/collections/${encodeURIComponent(token)}`, {
      method: "PATCH",
      body: JSON.stringify({ enabled }),
    }),
  deleteCollection: (token: string): Promise<{ ok: boolean }> =>
    request(`/collections/${encodeURIComponent(token)}`, { method: "DELETE" }),
  bulkDeleteCollections: (
    tokens: string[],
  ): Promise<{ ok: boolean; deleted: number }> =>
    request("/collections/bulk-delete", {
      method: "POST",
      body: JSON.stringify({ tokens }),
    }),
  publicCollection: (token: string, password?: string): Promise<PublicCollection> =>
    publicRequest(`/public/collect/${encodeURIComponent(token)}`, {
      headers: password ? { "X-Collect-Password": password } : undefined,
    }),
  submitPublicCollection: (
    token: string,
    form: FormData,
    password?: string,
  ): Promise<CollectionSubmissionResult> =>
    publicRequest(`/public/collect/${encodeURIComponent(token)}`, {
      method: "POST",
      body: form,
      headers: password ? { "X-Collect-Password": password } : undefined,
    }),
  revokeShare: (token: string): Promise<{ ok: boolean }> =>
    request(`/share/${encodeURIComponent(token)}`, { method: "DELETE" }),
  bulkRevokeShares: (tokens: string[]): Promise<{ ok: boolean; revoked: number }> =>
    request("/share/bulk-revoke", {
      method: "POST",
      body: JSON.stringify({ tokens }),
    }),
  publicShare: (token: string, password?: string): Promise<PublicShare> =>
    request(`/public/share/${encodeURIComponent(token)}`, {
      headers: password ? { "X-Share-Password": password } : {},
    }),
  publicShareMediaUrl: (token: string, mediaId: number, thumb = false): string =>
    `/api/public/share/${encodeURIComponent(token)}/media/${mediaId}${
      thumb ? "?thumb=1" : ""
    }`,

  getSettings: () => request("/settings"),
  putSettings: (body: Record<string, unknown>) =>
    request("/settings", { method: "PUT", body: JSON.stringify(body) }),
  exportSettings: (): Promise<SettingsExport> => request("/settings/export"),
  importSettings: (body: Record<string, unknown>) =>
    request<{ applied: number; skipped: number }>("/settings/import", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getStorage: (): Promise<StorageInfo> => request("/storage"),
  getTrashPurgePreview: (): Promise<TrashPurgeResult> =>
    request<TrashPurgeResult>("/settings/trash/purge/preview"),
  purgeExpiredTrash: (body: { dry_run?: boolean; confirm?: string } = {}): Promise<
    TrashPurgeResult & { ok: boolean }
  > =>
    request<TrashPurgeResult & { ok: boolean }>("/settings/trash/purge", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getAbout: (): Promise<AboutInfo> => request("/about"),
  getLogs: (
    query: LogsQuery | string,
    lines = 200,
    keyword = "",
    level = "",
  ): Promise<LogsResult> =>
    request(`/logs?${logQueryString(query, lines, keyword, level)}`),
  downloadLogs: (
    query: LogsQuery | string,
    lines = 200,
    keyword = "",
    level = "",
  ): Promise<Blob> =>
    sendBlob(`/logs/download?${logQueryString(query, lines, keyword, level)}`),
  listBackups: (): Promise<BackupsResult> => request("/backups"),
  createBackup: (passphrase?: string): Promise<CreateBackupResult> =>
    request("/backup", {
      method: "POST",
      body: JSON.stringify(passphrase ? { passphrase } : {}),
    }),
  deleteBackup: (name: string): Promise<{ ok: boolean; name: string }> =>
    request("/backup/delete", {
      method: "POST",
      body: JSON.stringify({ name }),
    }),
  verifyBackup: (name: string, passphrase?: string): Promise<BackupVerifyResult> =>
    request("/backup/verify", {
      method: "POST",
      body: JSON.stringify(passphrase ? { name, passphrase } : { name }),
    }),
  preflightBackup: (
    name: string,
    passphrase?: string,
  ): Promise<BackupPreflightResult> =>
    request("/backup/preflight", {
      method: "POST",
      body: JSON.stringify(passphrase ? { name, passphrase } : { name }),
    }),
  getRestoreStatus: (): Promise<RestoreStatus> =>
    request("/backup/restore/status"),
  restoreBackup: (name: string, passphrase?: string): Promise<RestoreBackupResult> =>
    request("/backup/restore", {
      method: "POST",
      body: JSON.stringify(passphrase ? { name, passphrase } : { name }),
    }),
  putSecrets: (body: Record<string, unknown>) =>
    request("/settings/secrets", { method: "PUT", body: JSON.stringify(body) }),
  testProxy: (url: string) =>
    request("/settings/proxy/test", {
      method: "POST",
      body: JSON.stringify({ url }),
    }),
  setProxy: (url: string) =>
    request("/settings/proxy", { method: "PUT", body: JSON.stringify({ url }) }),
  clearProxy: () => request("/settings/proxy", { method: "DELETE" }),
  testSettings: () => request("/settings/test", { method: "POST" }),

  getMode: () => request("/access/mode"),
  setMode: (mode: string) =>
    request("/access/mode", { method: "PUT", body: JSON.stringify({ mode }) }),
  getRules: () => request("/access/rules"),
  addRule: (body: Record<string, unknown>) =>
    request("/access/rules", { method: "POST", body: JSON.stringify(body) }),
  allowMessageSource: (messageId: number) =>
    request(`/access/rules/from-message/${messageId}`, { method: "POST" }),
  delRule: (id: number) => request(`/access/rules/${id}`, { method: "DELETE" }),
  getPending: () => request("/access/pending"),
  approve: (id: number) => request(`/access/pending/${id}/approve`, { method: "POST" }),
  deny: (id: number) => request(`/access/pending/${id}/deny`, { method: "POST" }),
  getAudit: (query: AuditQuery = {}): Promise<AuditPage> => {
    const suffix = auditQueryString(query);
    return request(`/access/audit${suffix ? `?${suffix}` : ""}`);
  },
  exportAudit: async (query: AuditQuery = {}): Promise<Blob> => {
    const suffix = auditQueryString(query);
    const path = `/access/audit/export${suffix ? `?${suffix}` : ""}`;
    const res = await send(path, {}, null);
    if (!res.ok) {
      let detail = res.statusText;
      try {
        const data = await res.json();
        detail = errorDetail(data, detail);
      } catch {
        detail = res.statusText;
      }
      if (res.status === 401) handleUnauthorized(path);
      throw new Error(detail);
    }
    return res.blob();
  },

  getSecurityEvents: (query: SecurityQuery = {}): Promise<SecurityPage> => {
    const suffix = securityQueryString(query);
    return request(`/security/events${suffix ? `?${suffix}` : ""}`);
  },
  getSecuritySummary: (): Promise<SecuritySummary> =>
    request("/security/summary"),
  exportSecurity: async (query: SecurityQuery = {}): Promise<Blob> => {
    const suffix = securityQueryString(query);
    const path = `/security/events/export${suffix ? `?${suffix}` : ""}`;
    const res = await send(path, {}, null);
    if (!res.ok) {
      let detail = res.statusText || "export failed";
      try {
        const data = await res.json();
        detail = errorDetail(data, detail);
      } catch {
        /* ignore */
      }
      if (res.status === 401) handleUnauthorized(path);
      throw new Error(detail);
    }
    return res.blob();
  },
  securityIgnore: (id: number) =>
    request(`/security/events/${id}/ignore`, { method: "POST" }),
  securityAllow: (id: number) =>
    request(`/security/events/${id}/allow`, { method: "POST" }),
  securityDeny: (id: number) =>
    request(`/security/events/${id}/deny`, { method: "POST" }),
  deleteSecurityEvent: (id: number) =>
    request(`/security/events/${id}`, { method: "DELETE" }),
  clearSecurityEvents: (status?: string): Promise<{ removed: number }> =>
    request(`/security/events/clear${status ? `?status=${encodeURIComponent(status)}` : ""}`, {
      method: "POST",
    }),

  getJobs: (params: JobsQuery = {}): Promise<JobsResult> => {
    const query = new URLSearchParams();
    if (params.status) query.set("status", params.status);
    if (params.type) query.set("type", params.type);
    if (params.limit != null) query.set("limit", String(params.limit));
    if (params.offset != null) query.set("offset", String(params.offset));
    if (params.failed_first) query.set("failed_first", "true");
    const suffix = query.toString();
    return request(`/jobs${suffix ? `?${suffix}` : ""}`);
  },
  retryJob: (id: number) => request(`/jobs/${id}/retry`, { method: "POST" }),
  retryJobs: (body: { ids?: number[]; status?: string }): Promise<{ changed: number; skipped: number[] }> =>
    request("/jobs/retry", { method: "POST", body: JSON.stringify(body) }),

  getMediaStatus: (
    id: number,
  ): Promise<{
    id: number;
    status: string;
    error: string | null;
    error_code?: string | null;
    stage?: string;
    queue_position?: number | null;
    job_id?: number | null;
    job_status?: string | null;
    attempts?: number;
    max_attempts?: number;
    next_retry_at?: string | null;
    retryable?: boolean;
  }> => request(`/media/${id}/status`),
  retryMedia: (id: number, force = false): Promise<{ ok: boolean; job_id: number; status: string }> =>
    request(`/media/${id}/retry${force ? "?force=true" : ""}`, { method: "POST" }),
  stopMedia: (id: number): Promise<{ ok: boolean; job_id: number; status: string }> =>
    request(`/media/${id}/stop`, { method: "POST" }),
  removeMedia: (id: number): Promise<{ ok: boolean; message_id: number }> =>
    request(`/media/${id}`, { method: "DELETE" }),
  stopJob: (id: number): Promise<{ ok: boolean; status: string }> =>
    request(`/jobs/${id}/stop`, { method: "POST" }),
};
