<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  api,
  errorDetail,
  handleUnauthorized,
  normalizePublicBaseUrl,
  type AboutInfo,
  type AppearanceWallpaper,
  type BackupItem,
  type BackupPreflightResult,
  type RestoreStatus,
  type StorageInfo,
  type TrashPurgeResult,
} from "../lib/api";
import { useI18n, type Locale } from "../lib/i18n";
import {
  isAllowedCustomWallpaper,
  useAppearance,
  type AccentPreset,
  type ChatDensity,
  type ChatWallpaper,
  type ChatWallpaperFit,
} from "../lib/appearance";
import { useTheme, type ThemeMode } from "../lib/theme";
import { formatDateTime, setTimezone } from "../lib/datetime";
import { setMaskAllMedia } from "../lib/media-preference";
import LogViewerDialog from "../components/LogViewerDialog.vue";
import Avatar from "../components/Avatar.vue";
import PageHeader from "../components/ui/PageHeader.vue";
import AppButton from "../components/ui/AppButton.vue";
import InfoTip from "../components/ui/InfoTip.vue";
import { confirmDialog } from "../lib/confirm";
import { copyTextToClipboard } from "../lib/clipboard";
import { useProfile } from "../lib/profile";

type Tab = "account" | "general" | "telegram" | "media" | "storage" | "backup" | "about";

interface StorageSource {
  title: string | null;
  tg_chat_id: number;
  message_count: number;
  media_count: number;
  media_bytes: number;
}

type StorageResponse = StorageInfo & { sources?: StorageSource[] };

interface StorageOrphanItem {
  name: string;
  size: number;
}

interface StorageOrphanStats {
  total: number;
  referenced: number;
  orphan: number;
  orphan_bytes: number;
  items: StorageOrphanItem[];
}

interface StorageDuplicateGroup {
  type: string;
  key: string;
  count: number;
  size_bytes: number;
  reclaimable_bytes: number;
}

interface StorageReport {
  limit: number;
  duplicates: StorageDuplicateGroup[];
  duplicate_group_count: number;
  duplicate_item_count: number;
  duplicate_reclaimable_bytes: number;
  orphan_blobs: StorageOrphanStats;
  orphan_thumbs: StorageOrphanStats;
}

interface StorageGcTarget {
  total: number;
  referenced: number;
  orphan: number;
  orphan_bytes: number;
  deleted: number;
  freed_bytes: number;
  items: StorageOrphanItem[];
}

interface StorageGcResult {
  dry_run: boolean;
  targets: string[];
  scanned: number;
  deleted: number;
  freed_bytes: number;
  orphans?: StorageGcTarget;
  thumbs?: StorageGcTarget;
  local?: StorageGcTarget;
  stickers?: StorageGcTarget;
  avatars?: StorageGcTarget;
  custom_emojis?: StorageGcTarget;
}

const route = useRoute();
const router = useRouter();
const { t, setLocale } = useI18n();
const { mode: themeMode, setTheme } = useTheme();
const {
  wallpaper,
  density,
  accent,
  customWallpaper,
  customWallpaperBlur,
  customWallpaperOpacity,
  customWallpaperDim,
  customWallpaperFit,
  setWallpaper,
  setDensity,
  setAccent,
  setCustomWallpaper,
  setCustomWallpaperBlur,
  setCustomWallpaperOpacity,
  setCustomWallpaperDim,
  setCustomWallpaperFit,
  resetCustomWallpaperOptions,
} = useAppearance();
const wallpaperUrlDraft = ref(customWallpaper.value.startsWith("data:") ? "" : customWallpaper.value);
const wallpaperError = ref("");
const wallpaperBusy = ref(false);
const wallpaperFileInput = ref<HTMLInputElement | null>(null);
const wallpapers = ref<AppearanceWallpaper[]>([]);
const wallpapersLoading = ref(false);
const wallpapersFailed = ref(false);
const wallpaperDeleting = ref<string | null>(null);

async function loadWallpapers() {
  wallpapersLoading.value = true;
  wallpapersFailed.value = false;
  try {
    const data = await api.listAppearanceWallpapers();
    wallpapers.value = data.items || [];
  } catch {
    wallpapers.value = [];
    wallpapersFailed.value = true;
  } finally {
    wallpapersLoading.value = false;
  }
}

const confirmedAppearance = {
  wallpaper: wallpaper.value as ChatWallpaper,
  accent: accent.value as AccentPreset,
  density: density.value as ChatDensity,
  blur: customWallpaperBlur.value,
  opacity: customWallpaperOpacity.value,
  dim: customWallpaperDim.value,
  fit: customWallpaperFit.value,
};
let appearanceWrite: Promise<void> = Promise.resolve();

function syncConfirmedAppearance(state: any) {
  if (!state) return;
  if (typeof state.wallpaper === "string") confirmedAppearance.wallpaper = state.wallpaper as ChatWallpaper;
  if (typeof state.accent === "string") confirmedAppearance.accent = state.accent as AccentPreset;
  if (typeof state.density === "string") confirmedAppearance.density = state.density as ChatDensity;
  if (state.blur != null) confirmedAppearance.blur = Number(state.blur);
  if (state.opacity != null) confirmedAppearance.opacity = Number(state.opacity);
  if (state.dim != null) confirmedAppearance.dim = Number(state.dim);
  if (typeof state.fit === "string") confirmedAppearance.fit = state.fit as ChatWallpaperFit;
}

function restoreConfirmedAppearance() {
  setWallpaper(confirmedAppearance.wallpaper);
  setAccent(confirmedAppearance.accent);
  setDensity(confirmedAppearance.density);
  setCustomWallpaperBlur(confirmedAppearance.blur);
  setCustomWallpaperOpacity(confirmedAppearance.opacity);
  setCustomWallpaperDim(confirmedAppearance.dim);
  setCustomWallpaperFit(confirmedAppearance.fit);
}

watch(customWallpaper, (value) => {
  wallpaperUrlDraft.value =
    value.startsWith("data:") || value.startsWith("/api/appearance/wallpaper")
      ? ""
      : value;
});

function persistAppearance(patch: Record<string, unknown>): Promise<void> {
  appearanceWrite = appearanceWrite.then(async () => {
    try {
      const state = await api.updateAppearance(patch);
      syncConfirmedAppearance(state);
    } catch (e: any) {
      restoreConfirmedAppearance();
      showNotice(e?.message || t("common.failed"), "error");
    }
  });
  return appearanceWrite;
}

function onWallpaperChange(value: ChatWallpaper) {
  setWallpaper(value);
  void persistAppearance({ wallpaper: value });
}

function onAccentChange(value: AccentPreset) {
  setAccent(value);
  void persistAppearance({ accent: value });
}

function onDensityChange(value: ChatDensity) {
  setDensity(value);
  void persistAppearance({ density: value });
}

function persistCustomWallpaperOptions() {
  void persistAppearance({
    blur: customWallpaperBlur.value,
    opacity: customWallpaperOpacity.value,
    dim: customWallpaperDim.value,
    fit: customWallpaperFit.value,
  });
}

function onCustomFitChange(value: ChatWallpaperFit) {
  setCustomWallpaperFit(value);
  persistCustomWallpaperOptions();
}

function resetCustomWallpaper() {
  resetCustomWallpaperOptions();
  persistCustomWallpaperOptions();
}

async function applyWallpaperUrl() {
  if (wallpaperBusy.value) return;
  const value = wallpaperUrlDraft.value.trim();
  wallpaperError.value = "";
  if (!value) {
    wallpaperBusy.value = true;
    try {
      const state = await api.updateAppearance({ custom_url: "", wallpaper: "grid" });
      setCustomWallpaper(state.custom_url || "");
      setWallpaper("grid");
      syncConfirmedAppearance(state);
      await loadWallpapers();
    } catch (e: any) {
      wallpaperError.value = e?.message || t("settings.wallpaperCustomUploadFailed");
    } finally {
      wallpaperBusy.value = false;
    }
    return;
  }
  if (!isAllowedCustomWallpaper(value)) {
    wallpaperError.value = t("settings.wallpaperCustomInvalid");
    return;
  }
  wallpaperBusy.value = true;
  try {
    const state = await api.updateAppearance({ custom_url: value, wallpaper: "custom" });
    setCustomWallpaper(state.custom_url || value);
    setWallpaper("custom");
    syncConfirmedAppearance(state);
    await loadWallpapers();
  } catch (e: any) {
    wallpaperError.value = e?.message || t("settings.wallpaperCustomInvalid");
  } finally {
    wallpaperBusy.value = false;
  }
}

async function clearCustomWallpaper() {
  wallpaperUrlDraft.value = "";
  wallpaperError.value = "";
  try {
    const state = await api.updateAppearance({ custom_url: "", wallpaper: "grid" });
    setCustomWallpaper(state.custom_url || "");
    setWallpaper("grid");
    syncConfirmedAppearance(state);
    await loadWallpapers();
  } catch (e: any) {
    wallpaperError.value = e?.message || t("settings.wallpaperCustomUploadFailed");
  }
}

async function selectUploadedWallpaper(item: AppearanceWallpaper) {
  if (wallpaperBusy.value || wallpaperDeleting.value) return;
  wallpaperError.value = "";
  wallpaperBusy.value = true;
  try {
    const state = await api.selectAppearanceWallpaper(item.id);
    wallpaperUrlDraft.value = "";
    setCustomWallpaper(state.custom_url || "");
    setWallpaper("custom");
    syncConfirmedAppearance(state);
    await loadWallpapers();
  } catch (e: any) {
    wallpaperError.value = e?.message || t("settings.wallpaperSelectFailed");
  } finally {
    wallpaperBusy.value = false;
  }
}

async function deleteUploadedWallpaper(item: AppearanceWallpaper) {
  if (wallpaperBusy.value || wallpaperDeleting.value) return;
  const ok = await confirmDialog({
    message: t("settings.wallpaperDeleteConfirm"),
    danger: true,
    confirmLabel: t("common.delete"),
  });
  if (!ok) return;
  wallpaperError.value = "";
  wallpaperDeleting.value = item.id;
  try {
    const state = await api.deleteAppearanceWallpaper(item.id);
    setCustomWallpaper(state.custom_url || "");
    setWallpaper((state.wallpaper || "grid") as ChatWallpaper);
    syncConfirmedAppearance(state);
    await loadWallpapers();
  } catch (e: any) {
    wallpaperError.value = e?.message || t("settings.wallpaperDeleteFailed");
  } finally {
    wallpaperDeleting.value = null;
  }
}

function triggerWallpaperUpload() {
  wallpaperFileInput.value?.click();
}

async function onWallpaperFile(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file || wallpaperBusy.value) return;
  if (file.size > 1.5 * 1024 * 1024) {
    wallpaperError.value = t("settings.wallpaperCustomTooLarge");
    return;
  }
  wallpaperError.value = "";
  wallpaperBusy.value = true;
  try {
    const state = await api.uploadAppearanceWallpaper(file);
    wallpaperUrlDraft.value = "";
    setCustomWallpaper(state.custom_url || "");
    setWallpaper("custom");
    syncConfirmedAppearance(state);
    await loadWallpapers();
  } catch (e: any) {
    wallpaperError.value = e?.message || t("settings.wallpaperCustomUploadFailed");
  } finally {
    wallpaperBusy.value = false;
  }
}

const CSRF_COOKIE = "vaultpup_csrf";
const CSRF_HEADER = "X-CSRF-Token";

function readCsrfCookie(): string | null {
  for (const part of document.cookie.split(";")) {
    const item = part.trim();
    const eq = item.indexOf("=");
    if (eq === -1) continue;
    if (item.slice(0, eq) === CSRF_COOKIE) return decodeURIComponent(item.slice(eq + 1));
  }
  return null;
}

async function refreshCsrfToken(): Promise<string | null> {
  await fetch("/api/me", { credentials: "include" });
  return readCsrfCookie();
}

async function storageRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method || "GET").toUpperCase();
  const isWrite = !["GET", "HEAD", "OPTIONS"].includes(method);
  let token = isWrite ? readCsrfCookie() : null;
  if (isWrite && !token) token = await refreshCsrfToken();
  const send = () => {
    const headers = new Headers(init.headers);
    if (!headers.has("Content-Type")) headers.set("Content-Type", "application/json");
    if (isWrite && token) headers.set(CSRF_HEADER, token);
    return fetch(`/api${path}`, { credentials: "include", ...init, headers });
  };
  let response = await send();
  if (isWrite && response.status === 403) {
    const fresh = await refreshCsrfToken();
    if (fresh && fresh !== token) {
      token = fresh;
      response = await send();
    }
  }
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const data = await response.json();
      detail = errorDetail(data, detail);
    } catch {
      detail = response.statusText;
    }
    if (response.status === 401) handleUnauthorized(path);
    throw new Error(detail);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

const tabKeys: Tab[] = ["account", "general", "telegram", "media", "storage", "backup", "about"];
function tabFromQuery(): Tab {
  const value = String(route.query.tab || "");
  return tabKeys.includes(value as Tab) ? (value as Tab) : "general";
}

const active = ref<Tab>(tabFromQuery());
const tabButtons = ref<HTMLButtonElement[]>([]);
const tabs = computed<{ key: Tab; label: string }[]>(() => [
  { key: "account", label: t("settings.tabAccount") },
  { key: "general", label: t("settings.tabGeneral") },
  { key: "telegram", label: t("settings.tabTelegram") },
  { key: "media", label: t("settings.tabMedia") },
  { key: "storage", label: t("settings.tabStorage") },
  { key: "backup", label: t("settings.tabBackup") },
  { key: "about", label: t("settings.tabAbout") },
]);

const { profile, loadProfile, setProfile } = useProfile();
const account = reactive({
  username: "",
  display_name: "",
  current_password: "",
});
const accountSaving = ref(false);
const passwordSaving = ref(false);
const avatarBusy = ref(false);
const avatarInput = ref<HTMLInputElement | null>(null);
const password = reactive({
  current_password: "",
  new_password: "",
  confirm_password: "",
});
const accountDirty = computed(
  () =>
    account.username.trim() !== (profile.value?.username || "") ||
    account.display_name.trim() !== (profile.value?.display_name || ""),
);
const passwordDirty = computed(
  () =>
    Boolean(password.current_password) ||
    Boolean(password.new_password) ||
    Boolean(password.confirm_password),
);

watch(
  profile,
  (value) => {
    if (!value) return;
    account.username = value.username || "";
    account.display_name = value.display_name || "";
  },
  { immediate: true },
);

watch(
  () => route.query.tab,
  () => {
    active.value = tabFromQuery();
  },
);

const notice = ref("");
const noticeType = ref<"ok" | "error">("ok");
let noticeTimer: number | undefined;

function showNotice(message: string, type: "ok" | "error" = "ok") {
  notice.value = message;
  noticeType.value = type;
  window.clearTimeout(noticeTimer);
  noticeTimer = window.setTimeout(() => (notice.value = ""), 3600);
}

function setTabButton(el: any, index: number) {
  if (el instanceof HTMLButtonElement) tabButtons.value[index] = el;
}

function onTabKeydown(event: KeyboardEvent, index: number) {
  const last = tabs.value.length - 1;
  let next: number | null = null;
  if (event.key === "ArrowRight") next = index === last ? 0 : index + 1;
  else if (event.key === "ArrowLeft") next = index === 0 ? last : index - 1;
  else if (event.key === "Home") next = 0;
  else if (event.key === "End") next = last;
  if (next == null) return;
  event.preventDefault();
  const target = next;
  setTab(tabs.value[target].key);
  void Promise.resolve().then(() => tabButtons.value[target]?.focus());
}

function setTab(tab: Tab) {
  active.value = tab;
  if (route.query.tab === tab) return;
  void router.replace({ path: route.path, query: { ...route.query, tab } });
}

function num(value: unknown, fallback: number): number {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

const plain = reactive({
  language: "zh" as Locale,
  timezone: "",
  page_size: 50,
  public_base_url: "",
  max_file_size_mb: 0,
  local_upload_max_files: 10,
  local_upload_max_file_mb: 200,
  local_upload_max_total_mb: 1024,
  thumb_max_px: 320,
  sticker_format: "webp",
  download_concurrency: 2,
  source_download_concurrency: 2,
  transcode_concurrency: 1,
  ffmpeg_threads: 0,
  job_timeout_seconds: 0,
  max_disk_mb: 0,
  tmp_ttl_hours: 24,
  backup_interval_hours: 0,
  backup_keep: 7,
  job_retention_days: 30,
  trash_retention_days: 0,
  allow_official_fallback: false,
  mask_all_media: false,
});
const savedPlain = reactive({
  language: "zh" as Locale,
  timezone: "",
  page_size: 50,
  public_base_url: "",
  max_file_size_mb: 0,
  local_upload_max_files: 10,
  local_upload_max_file_mb: 200,
  local_upload_max_total_mb: 1024,
  thumb_max_px: 320,
  sticker_format: "webp",
  download_concurrency: 2,
  source_download_concurrency: 2,
  transcode_concurrency: 1,
  ffmpeg_threads: 0,
  job_timeout_seconds: 0,
  max_disk_mb: 0,
  tmp_ttl_hours: 24,
  backup_interval_hours: 0,
  backup_keep: 7,
  job_retention_days: 30,
  trash_retention_days: 0,
  mask_all_media: false,
});

function snapshotPlain() {
  Object.assign(savedPlain, plain);
}

const generalDirty = computed(
  () =>
    plain.language !== savedPlain.language ||
    plain.timezone !== savedPlain.timezone ||
    num(plain.page_size, 50) !== savedPlain.page_size ||
    normalizePublicBaseUrl(plain.public_base_url) !==
      normalizePublicBaseUrl(savedPlain.public_base_url),
);
const mediaDirty = computed(
  () =>
    num(plain.max_file_size_mb, 0) !== savedPlain.max_file_size_mb ||
    num(plain.local_upload_max_files, 10) !== savedPlain.local_upload_max_files ||
    num(plain.local_upload_max_file_mb, 200) !== savedPlain.local_upload_max_file_mb ||
    num(plain.local_upload_max_total_mb, 1024) !== savedPlain.local_upload_max_total_mb ||
    num(plain.thumb_max_px, 320) !== savedPlain.thumb_max_px ||
    plain.sticker_format !== savedPlain.sticker_format ||
    num(plain.download_concurrency, 2) !== savedPlain.download_concurrency ||
    num(plain.source_download_concurrency, 2) !== savedPlain.source_download_concurrency ||
    num(plain.transcode_concurrency, 1) !== savedPlain.transcode_concurrency ||
    num(plain.ffmpeg_threads, 0) !== savedPlain.ffmpeg_threads ||
    num(plain.job_timeout_seconds, 0) !== savedPlain.job_timeout_seconds ||
    num(plain.max_disk_mb, 0) !== savedPlain.max_disk_mb ||
    num(plain.tmp_ttl_hours, 24) !== savedPlain.tmp_ttl_hours ||
    plain.mask_all_media !== savedPlain.mask_all_media,
);
const backupDirty = computed(
  () =>
    num(plain.backup_interval_hours, 0) !== savedPlain.backup_interval_hours ||
    num(plain.backup_keep, 7) !== savedPlain.backup_keep ||
    num(plain.job_retention_days, 30) !== savedPlain.job_retention_days,
);
const trashDirty = computed(
  () => num(plain.trash_retention_days, 0) !== savedPlain.trash_retention_days,
);
const secretsDirty = computed(() => Object.values(secrets).some((value) => value.trim()));

function resetGeneral() {
  plain.language = savedPlain.language;
  plain.timezone = savedPlain.timezone;
  plain.page_size = savedPlain.page_size;
  plain.public_base_url = savedPlain.public_base_url;
  setLocale(savedPlain.language);
}
function resetMedia() {
  plain.max_file_size_mb = savedPlain.max_file_size_mb;
  plain.local_upload_max_files = savedPlain.local_upload_max_files;
  plain.local_upload_max_file_mb = savedPlain.local_upload_max_file_mb;
  plain.local_upload_max_total_mb = savedPlain.local_upload_max_total_mb;
  plain.thumb_max_px = savedPlain.thumb_max_px;
  plain.sticker_format = savedPlain.sticker_format;
  plain.download_concurrency = savedPlain.download_concurrency;
  plain.source_download_concurrency = savedPlain.source_download_concurrency;
  plain.transcode_concurrency = savedPlain.transcode_concurrency;
  plain.ffmpeg_threads = savedPlain.ffmpeg_threads;
  plain.job_timeout_seconds = savedPlain.job_timeout_seconds;
  plain.max_disk_mb = savedPlain.max_disk_mb;
  plain.tmp_ttl_hours = savedPlain.tmp_ttl_hours;
  plain.mask_all_media = savedPlain.mask_all_media;
}
function resetBackup() {
  plain.backup_interval_hours = savedPlain.backup_interval_hours;
  plain.backup_keep = savedPlain.backup_keep;
  plain.job_retention_days = savedPlain.job_retention_days;
}
function resetTrash() {
  plain.trash_retention_days = savedPlain.trash_retention_days;
}

const secrets = reactive({ bot_token: "", api_id: "", api_hash: "" });
const proxyUrl = ref("");
const masked = ref<any>({});
const testResult = ref<any>(null);

const timezonePresets = [
  { value: "UTC", label: "UTC" },
  { value: "Asia/Shanghai", label: "Asia/Shanghai (UTC+8)" },
  { value: "Asia/Hong_Kong", label: "Asia/Hong_Kong (UTC+8)" },
  { value: "Asia/Taipei", label: "Asia/Taipei (UTC+8)" },
  { value: "Asia/Tokyo", label: "Asia/Tokyo (UTC+9)" },
  { value: "Asia/Singapore", label: "Asia/Singapore (UTC+8)" },
  { value: "Europe/London", label: "Europe/London" },
  { value: "Europe/Berlin", label: "Europe/Berlin" },
  { value: "Europe/Paris", label: "Europe/Paris" },
  { value: "America/New_York", label: "America/New_York" },
  { value: "America/Chicago", label: "America/Chicago" },
  { value: "America/Los_Angeles", label: "America/Los_Angeles" },
  { value: "Australia/Sydney", label: "Australia/Sydney" },
];
const timezoneOptions = computed(() => {
  const values = new Set(timezonePresets.map((item) => item.value));
  const options = [...timezonePresets];
  if (plain.timezone && !values.has(plain.timezone)) {
    options.unshift({ value: plain.timezone, label: plain.timezone });
  }
  return options;
});

watch(
  () => plain.timezone,
  (value) => {
    if (value) setTimezone(value);
  },
);

const savingGeneral = ref(false);
const savingSecrets = ref(false);
const savingProxy = ref(false);
const testingProxy = ref(false);
const proxyTestResult = ref<any>(null);
const logOpen = ref(false);
const logSource = ref("bot-api");
const logTitle = ref("");
const savingMedia = ref(false);
const savingBackupSettings = ref(false);
const backupBusy = ref(false);
const restoringBackup = ref("");
const restorePending = ref("");
const exporting = ref(false);
const importing = ref(false);
const fileInput = ref<HTMLInputElement | null>(null);

const storage = ref<StorageResponse | null>(null);
const storageLoading = ref(false);
const storageLoaded = ref(false);
const storageFailed = ref(false);
const storageReport = ref<StorageReport | null>(null);
const storageReportLoading = ref(false);
const storageReportLoaded = ref(false);
const storageReportFailed = ref(false);
const storageGcResult = ref<StorageGcResult | null>(null);
const storageGcBusy = ref(false);
const storageGcError = ref("");
const trashPreview = ref<TrashPurgeResult | null>(null);
const trashPreviewLoading = ref(false);
const trashPreviewLoaded = ref(false);
const trashPreviewFailed = ref(false);
const savingTrashSettings = ref(false);
const trashPurgeBusy = ref(false);
const trashPurgeError = ref("");
const backups = ref<BackupItem[]>([]);
const backupsLoading = ref(false);
const backupsLoaded = ref(false);
const backupsFailed = ref(false);
const lastBackupAt = ref<string | null>(null);
const lastBackupError = ref<string | null>(null);
const backupPassphrase = ref("");
const backupAutoPassphrase = ref("");
const deletingBackup = ref("");
const verifyTarget = ref("");
const verifyPassphrase = ref("");
const verifyBusy = ref("");
const restoreTarget = ref<BackupItem | null>(null);
const restorePassphrase = ref("");
const restorePasswordInput = ref<HTMLInputElement | null>(null);
const restorePreflight = ref<BackupPreflightResult | null>(null);
const preflightLoading = ref(false);
const preflightError = ref("");
const restorePanel = ref<HTMLElement | null>(null);
const restoreProgress = ref<RestoreStatus | null>(null);
let restorePollTimer: number | null = null;
let restoreTrigger: HTMLElement | null = null;
let verifyTrigger: HTMLElement | null = null;

const RESTORE_ACTIVE_STATES = new Set(["stop", "staging", "verify", "restore"]);

const about = ref<AboutInfo | null>(null);
const aboutLoading = ref(false);
const aboutFailed = ref(false);
const aboutLoaded = ref(false);

const DOCS_BASE = "https://github.com/MaroD1M/VaultPup/blob/main";
const docsLinks = [
  { key: "settings.docsManual", href: `${DOCS_BASE}/manual/README.md` },
  { key: "settings.docsReadme", href: `${DOCS_BASE}/README.md` },
];

function formatBytes(bytes: number | null | undefined): string {
  if (bytes == null || !Number.isFinite(bytes) || bytes < 0) {
    return t("common.unknown");
  }
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let value = bytes / 1024;
  let index = 0;
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024;
    index += 1;
  }
  const digits = value >= 100 ? 0 : value >= 10 ? 1 : 2;
  return `${value.toFixed(digits)} ${units[index]}`;
}

function storageTotal(info: StorageInfo): number | undefined {
  return info.disk_total ?? info.disk?.total;
}

function storageFree(info: StorageInfo): number | undefined {
  return info.disk_free ?? info.disk?.free;
}

function storageUsedPercent(info: StorageInfo): number {
  const total = storageTotal(info) ?? 0;
  const free = storageFree(info) ?? 0;
  if (total <= 0) return 0;
  return Math.min(100, Math.max(0, Math.round(((total - free) / total) * 100)));
}

const sourcesExpanded = ref(false);
const visibleSources = computed(() => {
  const list = storage.value?.sources ?? [];
  return sourcesExpanded.value ? list : list.slice(0, 5);
});

async function copyStoragePath() {
  const value = storage.value?.data_dir;
  if (!value) return;
  const ok = await copyTextToClipboard(String(value));
  showNotice(ok ? t("settings.pathCopied") : t("common.failed"), ok ? "ok" : "error");
}

function backupBytes(backup: BackupItem): number | undefined {
  return backup.size_bytes ?? backup.size;
}

function formatMtime(value: number | string | null): string {
  if (value == null || value === "") return "";
  let ms: number;
  if (typeof value === "number") {
    ms = value < 1e12 ? value * 1000 : value;
  } else {
    const asNumber = Number(value);
    if (String(value).trim() !== "" && Number.isFinite(asNumber)) {
      ms = asNumber < 1e12 ? asNumber * 1000 : asNumber;
    } else {
      ms = Date.parse(value);
    }
  }
  if (!Number.isFinite(ms)) return String(value);
  return formatDateTime(ms, String(value));
}

const GC_TARGETS = ["orphans", "thumbs", "local", "stickers", "avatars", "custom_emojis"] as const;

function gcTargetStats(result: StorageGcResult | null): StorageGcTarget[] {
  if (!result) return [];
  return GC_TARGETS.map((target) => (result as Record<string, any>)[target])
    .filter((item): item is StorageGcTarget => Boolean(item));
}

const storageOrphanCount = computed(() => {
  const fromGc = gcTargetStats(storageGcResult.value).reduce(
    (sum, item) => sum + (item.orphan ?? 0),
    0,
  );
  if (storageGcResult.value?.dry_run) return fromGc;
  return (
    (storageReport.value?.orphan_blobs.orphan ?? 0) +
    (storageReport.value?.orphan_thumbs.orphan ?? 0)
  );
});

const storageReclaimableBytes = computed(() =>
  gcTargetStats(storageGcResult.value).reduce(
    (sum, item) => sum + (item.orphan_bytes ?? 0),
    0,
  ),
);

function onLanguageChange(value: Locale) {
  plain.language = value;
}

async function saveAccount() {
  if (!accountDirty.value || accountSaving.value) return;
  const usernameChanged = account.username.trim() !== (profile.value?.username || "");
  if (usernameChanged && !account.current_password) {
    showNotice(t("settings.currentPasswordRequired"), "error");
    return;
  }
  accountSaving.value = true;
  try {
    const updated = await api.updateProfile({
      username: account.username.trim(),
      display_name: account.display_name.trim(),
      current_password: account.current_password || undefined,
    });
    setProfile(updated);
    account.current_password = "";
    showNotice(t("settings.profileSaved"));
  } catch (e: any) {
    showNotice(e?.message || t("common.failed"), "error");
  } finally {
    accountSaving.value = false;
  }
}

async function changePassword() {
  if (passwordSaving.value) return;
  if (password.new_password !== password.confirm_password) {
    showNotice(t("settings.passwordMismatch"), "error");
    return;
  }
  passwordSaving.value = true;
  try {
    const result = await api.changePassword({
      current_password: password.current_password,
      new_password: password.new_password,
      confirm_password: password.confirm_password,
    });
    setProfile(result.profile);
    password.current_password = "";
    password.new_password = "";
    password.confirm_password = "";
    showNotice(t("settings.passwordSaved"));
  } catch (e: any) {
    showNotice(e?.message || t("common.failed"), "error");
  } finally {
    passwordSaving.value = false;
  }
}

async function uploadAvatar(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  if (file.size > 5 * 1024 * 1024) {
    showNotice(t("settings.avatarTooLarge"), "error");
    return;
  }
  avatarBusy.value = true;
  try {
    const updated = await api.uploadAvatar(file);
    setProfile(updated);
    showNotice(t("settings.avatarSaved"));
  } catch (e: any) {
    showNotice(e?.message || t("common.failed"), "error");
  } finally {
    avatarBusy.value = false;
  }
}

async function removeAvatar() {
  if (avatarBusy.value) return;
  avatarBusy.value = true;
  try {
    const updated = await api.deleteAvatar();
    setProfile(updated);
    showNotice(t("settings.avatarRemoved"));
  } catch (e: any) {
    showNotice(e?.message || t("common.failed"), "error");
  } finally {
    avatarBusy.value = false;
  }
}

async function load() {
  try {
    const s = await api.getSettings();
    masked.value = s;
    plain.language = (s.language === "en" ? "en" : "zh") as Locale;
    setLocale(plain.language);
    plain.timezone = s.timezone || "UTC";
    setTimezone(plain.timezone);
    plain.page_size = num(s.page_size, 50);
    plain.public_base_url = normalizePublicBaseUrl(String(s.public_base_url || ""));
    plain.max_file_size_mb = num(s.max_file_size_mb, 0);
    plain.local_upload_max_files = num(s.local_upload_max_files, 10);
    plain.local_upload_max_file_mb = num(s.local_upload_max_file_mb, 200);
    plain.local_upload_max_total_mb = num(s.local_upload_max_total_mb, 1024);
    plain.thumb_max_px = num(s.thumb_max_px, 320);
    plain.sticker_format = s.sticker_format === "gif" ? "gif" : "webp";
    plain.download_concurrency = num(s.download_concurrency, 2);
    plain.source_download_concurrency = num(s.source_download_concurrency, 2);
    plain.transcode_concurrency = num(s.transcode_concurrency, 1);
    plain.ffmpeg_threads = num(s.ffmpeg_threads, 0);
    plain.job_timeout_seconds = num(s.job_timeout_seconds, 0);
    plain.max_disk_mb = num(s.max_disk_mb, 0);
    plain.tmp_ttl_hours = num(s.tmp_ttl_hours, 24);
    plain.backup_interval_hours = num(s.backup_interval_hours, 0);
    plain.backup_keep = num(s.backup_keep, 7);
    plain.job_retention_days = num(s.job_retention_days, 30);
    plain.trash_retention_days = num(s.trash_retention_days, 0);
    plain.allow_official_fallback = s.allow_official_fallback === true;
    plain.mask_all_media = s.mask_all_media === true;
    setMaskAllMedia(plain.mask_all_media);
    snapshotPlain();
  } catch (e: any) {
    showNotice(e?.message || t("settings.loadFailed"), "error");
  }
}

async function saveGeneral() {
  savingGeneral.value = true;
  try {
    const updated = await api.putSettings({
      language: plain.language,
      timezone: plain.timezone,
      page_size: plain.page_size,
      public_base_url: normalizePublicBaseUrl(plain.public_base_url),
    });
    plain.public_base_url = normalizePublicBaseUrl(String(updated.public_base_url || ""));
    setTimezone(plain.timezone);
    setLocale(plain.language);
    snapshotPlain();
    showNotice(t("settings.saved"));
  } catch (e: any) {
    showNotice(e?.message || t("common.failed"), "error");
  } finally {
    savingGeneral.value = false;
  }
}

async function saveMedia() {
  savingMedia.value = true;
  try {
    const updated = await api.putSettings({
      max_file_size_mb: plain.max_file_size_mb,
      local_upload_max_files: plain.local_upload_max_files,
      local_upload_max_file_mb: plain.local_upload_max_file_mb,
      local_upload_max_total_mb: plain.local_upload_max_total_mb,
      thumb_max_px: plain.thumb_max_px,
      sticker_format: plain.sticker_format,
      download_concurrency: plain.download_concurrency,
      source_download_concurrency: plain.source_download_concurrency,
      transcode_concurrency: plain.transcode_concurrency,
      ffmpeg_threads: plain.ffmpeg_threads,
      job_timeout_seconds: plain.job_timeout_seconds,
      max_disk_mb: plain.max_disk_mb,
      tmp_ttl_hours: plain.tmp_ttl_hours,
      mask_all_media: plain.mask_all_media,
    });
    setMaskAllMedia(updated.mask_all_media);
    snapshotPlain();
    showNotice(t("settings.mediaSaved"));
  } catch (e: any) {
    showNotice(e?.message || t("common.failed"), "error");
  } finally {
    savingMedia.value = false;
  }
}

async function saveBackupSettings() {
  savingBackupSettings.value = true;
  try {
    await api.putSettings({
      backup_interval_hours: plain.backup_interval_hours,
      backup_keep: plain.backup_keep,
      job_retention_days: plain.job_retention_days,
    });
    const autoPassphrase = backupAutoPassphrase.value.trim();
    if (autoPassphrase) {
      masked.value = await api.putSecrets({ backup_passphrase: autoPassphrase });
      backupAutoPassphrase.value = "";
    }
    snapshotPlain();
    showNotice(t("settings.backupSaved"));
  } catch (e: any) {
    showNotice(e?.message || t("common.failed"), "error");
  } finally {
    savingBackupSettings.value = false;
  }
}

async function saveTrashSettings() {
  savingTrashSettings.value = true;
  try {
    await api.putSettings({ trash_retention_days: plain.trash_retention_days });
    snapshotPlain();
    showNotice(t("settings.trashRetentionSaved"));
    await loadTrashPurgePreview();
  } catch (e: any) {
    showNotice(e?.message || t("common.failed"), "error");
  } finally {
    savingTrashSettings.value = false;
  }
}

async function loadTrashPurgePreview() {
  trashPreviewLoading.value = true;
  trashPreviewFailed.value = false;
  try {
    trashPreview.value = await api.getTrashPurgePreview();
  } catch {
    trashPreviewFailed.value = true;
  } finally {
    trashPreviewLoading.value = false;
    trashPreviewLoaded.value = true;
  }
}

async function runTrashPurge() {
  if (!trashPreview.value) return;
  if (trashPreview.value.retention_days <= 0 || trashPreview.value.candidates === 0) return;
  const confirmed = await confirmDialog({
    message: t("settings.trashPurgeConfirm", { count: trashPreview.value.candidates }),
    danger: true,
  });
  if (!confirmed) return;
  trashPurgeBusy.value = true;
  trashPurgeError.value = "";
  try {
    const result = await api.purgeExpiredTrash({ dry_run: false, confirm: "PURGE" });
    showNotice(
      t("settings.trashPurgeDone", {
        messages: result.purged,
        files: result.deleted_files,
        shares: result.share_links,
      }),
    );
    storageLoaded.value = false;
    await Promise.all([loadStorage(), loadTrashPurgePreview()]);
  } catch (e: any) {
    trashPurgeError.value = e?.message || t("settings.trashPurgeFailed");
    showNotice(trashPurgeError.value, "error");
  } finally {
    trashPurgeBusy.value = false;
  }
}

async function saveSecrets() {
  savingSecrets.value = true;
  try {
    const body: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(secrets)) if (v) body[k] = v;
    masked.value = await api.putSecrets(body);
    secrets.bot_token = secrets.api_id = secrets.api_hash = "";
    showNotice(t("settings.credsSaved"));
    await runTest();
  } catch (e: any) {
    showNotice(e?.message || t("common.failed"), "error");
  } finally {
    savingSecrets.value = false;
  }
}

async function saveProxy() {
  savingProxy.value = true;
  try {
    masked.value = await api.setProxy(proxyUrl.value.trim());
    proxyUrl.value = "";
    showNotice(t("settings.proxySaved"));
    await runTest();
  } catch (e: any) {
    showNotice(e?.message || t("common.failed"), "error");
  } finally {
    savingProxy.value = false;
  }
}

function openLog(source: "uvicorn" | "bot-api" | "supervisord") {
  logSource.value = source;
  logTitle.value =
    source === "uvicorn"
      ? t("logs.uvicorn")
      : source === "bot-api"
        ? t("logs.botApi")
        : t("logs.supervisord");
  logOpen.value = true;
}

async function saveOfficialFallback() {
  try {
    await api.putSettings({ allow_official_fallback: plain.allow_official_fallback });
    showNotice(t("settings.fallbackSaved"));
  } catch (e: any) {
    showNotice(e?.message || t("common.failed"), "error");
  }
}

async function testProxyDraft() {
  testingProxy.value = true;
  proxyTestResult.value = null;
  try {
    proxyTestResult.value = await api.testProxy(proxyUrl.value.trim());
  } catch (e: any) {
    proxyTestResult.value = { ok: false, error: e?.message || t("common.failed") };
  } finally {
    testingProxy.value = false;
  }
}

async function clearProxy() {
  const clearOk = await confirmDialog({ message: t("settings.clearProxyConfirm"), danger: true });
  if (!clearOk) return;
  savingProxy.value = true;
  try {
    masked.value = await api.clearProxy();
    showNotice(t("settings.proxyCleared"));
    await runTest();
  } catch (e: any) {
    showNotice(e?.message || t("common.failed"), "error");
  } finally {
    savingProxy.value = false;
  }
}

async function runTest() {
  try {
    testResult.value = await api.testSettings();
  } catch (e: any) {
    testResult.value = { error: e?.message || t("settings.testFailed") };
  }
}

async function loadStorage() {
  storageLoading.value = true;
  storageFailed.value = false;
  try {
    storage.value = await api.getStorage();
  } catch {
    storageFailed.value = true;
  } finally {
    storageLoading.value = false;
    storageLoaded.value = true;
  }
}

async function loadStorageReport() {
  storageReportLoading.value = true;
  storageReportFailed.value = false;
  try {
    storageReport.value = await storageRequest<StorageReport>("/storage/report?limit=20");
  } catch {
    storageReportFailed.value = true;
  } finally {
    storageReportLoading.value = false;
    storageReportLoaded.value = true;
  }
}

async function scanStorage() {
  storageReportLoading.value = true;
  storageReportFailed.value = false;
  storageGcError.value = "";
  try {
    const [report, dryRun] = await Promise.all([
      storageRequest<StorageReport>("/storage/report?limit=20"),
      storageRequest<StorageGcResult>("/storage/gc", {
        method: "POST",
        body: JSON.stringify({ dry_run: true, targets: [...GC_TARGETS] }),
      }),
    ]);
    storageReport.value = report;
    storageGcResult.value = dryRun;
  } catch (e: any) {
    storageReportFailed.value = true;
    storageGcError.value = e?.message || t("settings.storageScanFailed");
  } finally {
    storageReportLoading.value = false;
    storageReportLoaded.value = true;
  }
}

async function runStorageGc() {
  if (!storageOrphanCount.value) return;
  const confirmed = await confirmDialog({
    message: t("settings.storageGcConfirmAll", {
      count: storageOrphanCount.value,
      bytes: formatBytes(storageReclaimableBytes.value),
    }),
    danger: true,
  });
  if (!confirmed) return;
  storageGcBusy.value = true;
  storageGcError.value = "";
  try {
    const result = await storageRequest<StorageGcResult>("/storage/gc", {
      method: "POST",
      body: JSON.stringify({
        dry_run: false,
        targets: [...GC_TARGETS],
        confirm: "DELETE",
      }),
    });
    storageGcResult.value = result;
    showNotice(
      t("settings.storageGcDone", {
        deleted: result.deleted,
        bytes: formatBytes(result.freed_bytes),
      }),
    );
    storageLoaded.value = false;
    await Promise.all([loadStorage(), loadStorageReport()]);
  } catch (e: any) {
    storageGcError.value = e?.message || t("settings.storageGcFailed");
    showNotice(storageGcError.value, "error");
  } finally {
    storageGcBusy.value = false;
  }
}

async function loadBackups() {
  backupsLoading.value = true;
  backupsFailed.value = false;
  try {
    const data = await api.listBackups();
    backups.value = data.items || [];
    lastBackupAt.value = data.last_backup_at ?? null;
    lastBackupError.value = data.last_backup_error ?? null;
  } catch {
    backupsFailed.value = true;
  } finally {
    backupsLoading.value = false;
    backupsLoaded.value = true;
  }
}

async function loadAbout() {
  aboutLoading.value = true;
  aboutFailed.value = false;
  try {
    about.value = await api.getAbout();
  } catch {
    aboutFailed.value = true;
  } finally {
    aboutLoading.value = false;
    aboutLoaded.value = true;
  }
}

async function ensureStorage() {
  if (!storageLoaded.value) await loadStorage();
  if (!storageReportLoaded.value) await scanStorage();
  if (!trashPreviewLoaded.value) await loadTrashPurgePreview();
}

async function ensureBackups() {
  if (!backupsLoaded.value) await loadBackups();
}

async function ensureAbout() {
  if (!aboutLoaded.value) await loadAbout();
}

const restoreBusy = computed(
  () =>
    !!restoringBackup.value ||
    (!!restoreProgress.value && RESTORE_ACTIVE_STATES.has(restoreProgress.value.state)),
);

let restorePollToken = 0;
let restoreTickBusy = false;

function stopRestorePolling() {
  restorePollToken += 1;
  if (restorePollTimer !== null) {
    window.clearInterval(restorePollTimer);
    restorePollTimer = null;
  }
}

function startRestorePolling() {
  stopRestorePolling();
  const token = ++restorePollToken;
  const tick = async () => {
    if (token !== restorePollToken || restoreTickBusy) return;
    restoreTickBusy = true;
    try {
      const status = await api.getRestoreStatus();
      if (token !== restorePollToken) return;
      restoreProgress.value = status;
      if (
        status.state === "done" ||
        status.state === "error" ||
        status.state === "idle"
      ) {
        stopRestorePolling();
      }
    } catch {
      return;
    } finally {
      restoreTickBusy = false;
    }
  };
  restorePollTimer = window.setInterval(tick, 1000);
  void tick();
}

async function rehydrateRestore() {
  try {
    const status = await api.getRestoreStatus();
    if (!status || !status.state || status.state === "idle") return;
    restoreProgress.value = status;
    if (RESTORE_ACTIVE_STATES.has(status.state)) {
      restorePending.value = t("settings.backupRestoreInProgress");
      startRestorePolling();
    }
  } catch {
    /* ignore */
  }
}

async function runVerify(name: string, passphrase?: string) {
  verifyBusy.value = name;
  try {
    const result = await api.verifyBackup(name, passphrase);
    showNotice(t("settings.backupVerified", { integrity: result.integrity }));
  } catch (e: any) {
    showNotice(e?.message || t("settings.backupVerifyFailed"), "error");
  } finally {
    verifyBusy.value = "";
  }
}

function startVerify(backup: BackupItem) {
  verifyTrigger = document.activeElement as HTMLElement | null;
  if (!backup.encrypted) {
    void runVerify(backup.name);
    return;
  }
  verifyTarget.value = backup.name;
  verifyPassphrase.value = "";
  nextTick(() => document.getElementById(`settings-backup-verify-${backup.name}`)?.focus());
}

function cancelVerify() {
  verifyTarget.value = "";
  verifyPassphrase.value = "";
  verifyTrigger?.focus();
}

async function confirmVerify() {
  const name = verifyTarget.value;
  if (!name) return;
  const secret = verifyPassphrase.value;
  verifyPassphrase.value = "";
  verifyTarget.value = "";
  await runVerify(name, secret || undefined);
  verifyTrigger?.focus();
}

async function deleteBackup(backup: BackupItem) {
  if (backupBusy.value || restoringBackup.value || deletingBackup.value) return;
  const ok = await confirmDialog({
    message: t("settings.backupDeleteConfirm", { name: backup.name }),
    danger: true,
    confirmLabel: t("common.delete"),
  });
  if (!ok) return;
  deletingBackup.value = backup.name;
  try {
    await api.deleteBackup(backup.name);
    if (restoreTarget.value?.name === backup.name) closeRestore();
    if (verifyTarget.value === backup.name) {
      verifyTarget.value = "";
      verifyPassphrase.value = "";
    }
    showNotice(t("settings.backupDeleted", { name: backup.name }));
    backupsLoaded.value = false;
    storageLoaded.value = false;
    await Promise.all([loadBackups(), loadStorage()]);
  } catch (e: any) {
    showNotice(e?.message || t("settings.backupDeleteFailed"), "error");
  } finally {
    deletingBackup.value = "";
  }
}

async function createBackup() {
  backupBusy.value = true;
  const secret = backupPassphrase.value;
  backupPassphrase.value = "";
  try {
    const res = await api.createBackup(secret || undefined);
    showNotice(
      t(res.encrypted ? "settings.backupCreatedEncrypted" : "settings.backupCreated", {
        size: formatBytes(res.size_bytes ?? res.size),
      }),
    );
    backupsLoaded.value = false;
    storageLoaded.value = false;
    await Promise.all([loadBackups(), loadStorage()]);
  } catch (e: any) {
    showNotice(e?.message || t("settings.backupFailed"), "error");
  } finally {
    backupBusy.value = false;
  }
}

function openRestore(backup: BackupItem) {
  restoreTrigger = document.activeElement as HTMLElement | null;
  restoreTarget.value = backup;
  restorePassphrase.value = "";
  restorePreflight.value = null;
  preflightError.value = "";
  restoreProgress.value = null;
  restorePending.value = "";
  if (backup.encrypted) {
    nextTick(() => restorePasswordInput.value?.focus());
  } else {
    void runPreflight();
  }
}

function closeRestore() {
  stopRestorePolling();
  restoreTarget.value = null;
  restorePassphrase.value = "";
  restorePreflight.value = null;
  preflightError.value = "";
  restoreProgress.value = null;
  restoreTrigger?.focus();
}

async function runPreflight() {
  const target = restoreTarget.value;
  if (!target) return;
  preflightLoading.value = true;
  preflightError.value = "";
  try {
    restorePreflight.value = await api.preflightBackup(
      target.name,
      restorePassphrase.value || undefined,
    );
    nextTick(() => restorePanel.value?.focus());
  } catch (e: any) {
    restorePreflight.value = null;
    preflightError.value = e?.message || t("settings.backupPreflightFailed");
  } finally {
    preflightLoading.value = false;
  }
}

async function confirmRestore() {
  const target = restoreTarget.value;
  const preflight = restorePreflight.value;
  if (!target || !preflight?.can_restore) return;
  const restoreOk = await confirmDialog({
    message: t("settings.backupRestoreConfirm", { name: target.name }),
    danger: true,
  });
  if (!restoreOk) return;
  const name = target.name;
  const secret = restorePassphrase.value;
  restorePassphrase.value = "";
  restoringBackup.value = name;
  restorePending.value = "";
  restoreProgress.value = {
    state: "stop",
    name,
    error: null,
    started_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
  };
  startRestorePolling();
  try {
    const result = await api.restoreBackup(name, secret || undefined);
    restorePending.value = t("settings.backupRestoreDone", {
      safety: result.safety_backup_name,
    });
    showNotice(restorePending.value);
    backupsLoaded.value = false;
    storageLoaded.value = false;
    await Promise.all([loadBackups(), loadStorage()]);
  } catch (e: any) {
    restoreProgress.value = {
      state: "error",
      name,
      error: e?.message || t("settings.backupRestoreFailed"),
      started_at: restoreProgress.value?.started_at ?? null,
      updated_at: new Date().toISOString(),
    };
    showNotice(e?.message || t("settings.backupRestoreFailed"), "error");
  } finally {
    stopRestorePolling();
    restoringBackup.value = "";
  }
}

onUnmounted(() => {
  stopRestorePolling();
});

async function exportSettings() {
  exporting.value = true;
  try {
    const data = await api.exportSettings();
    const blob = new Blob([JSON.stringify(data, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `vaultpup-settings-${new Date().toISOString().slice(0, 10)}.json`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
    showNotice(t("settings.exported"));
  } catch (e: any) {
    showNotice(e?.message || t("settings.exportFailed"), "error");
  } finally {
    exporting.value = false;
  }
}

function pickImport() {
  fileInput.value?.click();
}

async function onImportFile(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  importing.value = true;
  try {
    const text = await file.text();
    let parsed: unknown;
    try {
      parsed = JSON.parse(text);
    } catch {
      throw new Error(t("settings.invalidFile"));
    }
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error(t("settings.invalidFile"));
    }
    const res = await api.importSettings(parsed as Record<string, unknown>);
    showNotice(
      t("settings.imported", {
        applied: res?.applied ?? 0,
        skipped: res?.skipped ?? 0,
      }),
    );
    await load();
    if (storageLoaded.value) {
      storageLoaded.value = false;
      await ensureStorage();
    }
  } catch (e: any) {
    showNotice(e?.message || t("settings.importFailed"), "error");
  } finally {
    importing.value = false;
  }
}

watch(active, (tab) => {
  if (tab === "telegram") {
    void runTest();
  }
  if (tab === "general") void loadWallpapers();
  if (tab === "storage") void ensureStorage();
  if (tab === "backup") void ensureBackups();
  if (tab === "about") void ensureAbout();
});

onMounted(() => {
  void load();
  void loadProfile();
  void loadWallpapers();
  if (active.value === "storage") void ensureStorage();
  if (active.value === "backup") void ensureBackups();
  void rehydrateRestore();
});
</script>

<template>
  <div class="flex h-full flex-col">
    <PageHeader :title="t('settings.title')" />
    <div class="min-h-0 flex-1 overflow-y-auto">
    <div class="mx-auto w-full max-w-[74rem] px-4 py-5 sm:px-6 sm:py-6">
    <div class="settings-layout">
    <div
      role="tablist"
      :aria-label="t('settings.tabsLabel')"
      class="settings-nav"
    >
      <button
        v-for="(tab, index) in tabs"
        :key="tab.key"
        :ref="(el) => setTabButton(el, index)"
        type="button"
        role="tab"
        class="settings-tab"
        :class="active === tab.key ? 'settings-tab-active' : ''"
        :aria-selected="active === tab.key"
        :tabindex="active === tab.key ? 0 : -1"
        @click="setTab(tab.key)"
        @keydown="onTabKeydown($event, index)"
      >
        {{ tab.label }}
      </button>
    </div>

    <div class="settings-content">
    <p
      v-if="notice"
      class="workspace-form mb-4 rounded-xl px-3.5 py-2.5 text-body"
      :class="
        noticeType === 'error'
          ? 'bg-danger/15 text-danger'
          : 'bg-success/10 text-success'
      "
      aria-live="polite"
    >
      {{ notice }}
    </p>

    <section
      v-if="active === 'account'"
      role="tabpanel"
      :aria-label="t('settings.tabAccount')"
      class="workspace-form space-y-4"
    >
      <div class="card flex flex-wrap items-center gap-4">
        <Avatar
          kind="profile"
          :id="profile?.id ?? 0"
          :src="profile?.avatar_url"
          :name="profile?.display_name || profile?.username || ''"
          :size="72"
        />
        <div class="min-w-0 flex-1">
          <h3 class="text-body font-semibold">{{ t("settings.accountAvatar") }}</h3>
          <p class="mt-1 text-meta text-muted">{{ t("settings.avatarHint") }}</p>
          <div class="mt-3 flex flex-wrap items-center gap-2">
            <input
              ref="avatarInput"
              type="file"
              accept="image/jpeg,image/png,image/webp"
              class="sr-only"
              @change="uploadAvatar"
            />
            <AppButton
              :loading="avatarBusy"
              :disabled="avatarBusy"
              @click="avatarInput?.click()"
            >
              {{ t("settings.avatarUpload") }}
            </AppButton>
            <AppButton
              v-if="profile?.avatar_url"
              :disabled="avatarBusy"
              @click="removeAvatar"
            >
              {{ t("settings.avatarRemove") }}
            </AppButton>
          </div>
        </div>
      </div>

      <form class="card grid gap-3 md:grid-cols-2" @submit.prevent="saveAccount">
        <h3 class="text-body font-semibold md:col-span-2">{{ t("settings.profileTitle") }}</h3>
        <div>
          <label class="label" for="settings-account-username">{{ t("settings.username") }}</label>
          <input
            id="settings-account-username"
            v-model="account.username"
            class="input"
            autocomplete="username"
            required
          />
        </div>
        <div>
          <label class="label" for="settings-account-display-name">{{ t("settings.displayName") }}</label>
          <input
            id="settings-account-display-name"
            v-model="account.display_name"
            class="input"
            autocomplete="nickname"
          />
        </div>
        <div class="md:col-span-2">
          <label class="label" for="settings-account-current-password">
            {{ t("settings.currentPassword") }}
          </label>
          <input
            id="settings-account-current-password"
            v-model="account.current_password"
            type="password"
            class="input"
            autocomplete="current-password"
          />
          <p class="mt-1 text-meta text-muted">{{ t("settings.currentPasswordHint") }}</p>
        </div>
        <div class="flex items-center gap-2 md:col-span-2">
          <AppButton
            type="submit"
            variant="primary"
            :loading="accountSaving"
            :disabled="accountSaving || !accountDirty"
          >
            {{ accountSaving ? t("common.saving") : t("settings.saveProfile") }}
          </AppButton>
        </div>
      </form>

      <form class="card grid gap-3 md:grid-cols-3" @submit.prevent="changePassword">
        <h3 class="text-body font-semibold md:col-span-3">{{ t("settings.passwordTitle") }}</h3>
        <div>
          <label class="label" for="settings-password-current">{{ t("settings.currentPassword") }}</label>
          <input
            id="settings-password-current"
            v-model="password.current_password"
            type="password"
            class="input"
            autocomplete="current-password"
            required
          />
        </div>
        <div>
          <label class="label" for="settings-password-new">{{ t("settings.newPassword") }}</label>
          <input
            id="settings-password-new"
            v-model="password.new_password"
            type="password"
            class="input"
            autocomplete="new-password"
            minlength="8"
            required
          />
        </div>
        <div>
          <label class="label" for="settings-password-confirm">{{ t("settings.confirmPassword") }}</label>
          <input
            id="settings-password-confirm"
            v-model="password.confirm_password"
            type="password"
            class="input"
            autocomplete="new-password"
            minlength="8"
            required
          />
        </div>
        <div class="flex items-center gap-2 md:col-span-3">
          <AppButton
            type="submit"
            variant="primary"
            :loading="passwordSaving"
            :disabled="passwordSaving || !passwordDirty"
          >
            {{ passwordSaving ? t("common.saving") : t("settings.changePassword") }}
          </AppButton>
        </div>
      </form>
    </section>

    <section
      v-if="active === 'general'"
      role="tabpanel"
      :aria-label="t('settings.tabGeneral')"
      class="workspace-form"
    >
      <div class="card grid gap-3 md:grid-cols-2">
        <div class="flex items-center gap-2 md:col-span-2">
          <h3 class="text-body font-semibold">{{ t("settings.general") }}</h3>
          <span v-if="generalDirty" class="chip border-warning/40 bg-warning/10 text-warning">{{ t("settings.unsaved") }}</span>
        </div>
        <div>
          <label class="label" for="settings-language">{{ t("settings.language") }}</label>
          <select
            id="settings-language"
            :value="plain.language"
            class="input"
            @change="onLanguageChange(($event.target as HTMLSelectElement).value as Locale)"
          >
            <option value="zh">中文</option>
            <option value="en">English</option>
          </select>
        </div>
        <div>
          <label class="label" for="settings-timezone">{{ t("settings.timezone") }}</label>
          <select id="settings-timezone" v-model="plain.timezone" class="input">
            <option v-for="zone in timezoneOptions" :key="zone.value" :value="zone.value">
              {{ zone.label }}
            </option>
          </select>
        </div>
        <div>
          <label class="label" for="settings-page-size">{{ t("settings.pageSize") }}</label>
          <input
            id="settings-page-size"
            v-model.number="plain.page_size"
            type="number"
            min="1"
            class="input"
          />
        </div>
        <div>
          <label class="label" for="settings-public-base-url">{{ t("settings.publicBaseUrl") }}</label>
          <input
            id="settings-public-base-url"
            v-model="plain.public_base_url"
            type="url"
            class="input"
            :placeholder="t('settings.publicBaseUrlPlaceholder')"
          />
          <p class="mt-1 text-meta text-muted">{{ t("settings.publicBaseUrlHint") }}</p>
        </div>
        <div class="flex items-center gap-2 md:col-span-2">
          <AppButton variant="primary" :disabled="savingGeneral || !generalDirty" :loading="savingGeneral" @click="saveGeneral">
            {{ savingGeneral ? t("common.saving") : t("settings.save") }}
          </AppButton>
          <button v-if="generalDirty" type="button" class="text-meta text-muted transition-colors hover:text-fg" @click="resetGeneral">
            {{ t("settings.discard") }}
          </button>
        </div>
      </div>

      <div class="card space-y-3">
        <h3 class="text-body font-semibold">{{ t("settings.appearanceTitle") }}</h3>
        <p class="text-meta text-muted">{{ t("settings.appearanceImmediate") }}</p>
        <div>
          <label class="label" for="settings-theme">{{ t("settings.theme") }}</label>
          <select
            id="settings-theme"
            :value="themeMode"
            class="input"
            @change="setTheme(($event.target as HTMLSelectElement).value as ThemeMode)"
          >
            <option value="system">{{ t("settings.themeSystem") }}</option>
            <option value="dark">{{ t("settings.themeDark") }}</option>
            <option value="light">{{ t("settings.themeLight") }}</option>
          </select>
        </div>
        <div>
          <label class="label" for="settings-accent">{{ t("settings.accent") }}</label>
          <select
            id="settings-accent"
            :value="accent"
            class="input min-h-[44px] sm:min-h-control-lg"
            @change="onAccentChange(($event.target as HTMLSelectElement).value as AccentPreset)"
          >
            <option value="blue">{{ t("settings.accentBlue") }}</option>
            <option value="teal">{{ t("settings.accentTeal") }}</option>
            <option value="violet">{{ t("settings.accentViolet") }}</option>
            <option value="rose">{{ t("settings.accentRose") }}</option>
            <option value="amber">{{ t("settings.accentAmber") }}</option>
            <option value="emerald">{{ t("settings.accentEmerald") }}</option>
          </select>
        </div>
        <div>
          <label class="label" for="settings-wallpaper">{{ t("settings.chatWallpaper") }}</label>
          <select
            id="settings-wallpaper"
            :value="wallpaper"
            class="input min-h-[44px] sm:min-h-control-lg"
            @change="onWallpaperChange(($event.target as HTMLSelectElement).value as ChatWallpaper)"
          >
            <option value="none">{{ t("settings.wallpaperNone") }}</option>
            <option value="grid">{{ t("settings.wallpaperGrid") }}</option>
            <option value="dots">{{ t("settings.wallpaperDots") }}</option>
            <option value="soft">{{ t("settings.wallpaperSoft") }}</option>
            <option value="waves">{{ t("settings.wallpaperWaves") }}</option>
            <option value="aurora">{{ t("settings.wallpaperAurora") }}</option>
            <option value="paper">{{ t("settings.wallpaperPaper") }}</option>
            <option value="custom">{{ t("settings.wallpaperCustom") }}</option>
          </select>
        </div>
        <div v-if="wallpaper === 'custom'" class="space-y-2 rounded-lg border border-line/70 bg-panel2/50 p-3">
          <label class="label" for="settings-wallpaper-url">{{ t("settings.wallpaperCustomUrl") }}</label>
          <div class="flex flex-wrap items-center gap-2">
            <input
              id="settings-wallpaper-url"
              v-model="wallpaperUrlDraft"
              type="url"
              class="input min-h-[44px] min-w-0 flex-1 sm:min-h-control-lg"
              :placeholder="t('settings.wallpaperCustomPlaceholder')"
              @keydown.enter.prevent="applyWallpaperUrl"
            />
            <AppButton :loading="wallpaperBusy" :disabled="wallpaperBusy" @click="applyWallpaperUrl">{{ t("settings.wallpaperCustomApply") }}</AppButton>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <input
              ref="wallpaperFileInput"
              type="file"
              accept="image/*"
              class="sr-only"
              @change="onWallpaperFile"
            />
            <AppButton :loading="wallpaperBusy" :disabled="wallpaperBusy" @click="triggerWallpaperUpload">{{ t("settings.wallpaperCustomUpload") }}</AppButton>
            <button v-if="customWallpaper" type="button" class="text-meta text-muted transition-colors hover:text-fg" @click="clearCustomWallpaper">
              {{ t("settings.wallpaperCustomClear") }}
            </button>
          </div>
          <div class="space-y-2">
            <div class="flex items-center justify-between gap-2">
              <span class="label !mb-0">{{ t("settings.wallpaperLibrary") }}</span>
              <span v-if="wallpapersLoading" class="text-meta text-muted">{{ t("common.loading") }}</span>
            </div>
            <div v-if="wallpapersFailed" class="flex items-center gap-2 text-meta text-danger" role="alert">
              <span>{{ t("settings.wallpaperLibraryLoadFailed") }}</span>
              <AppButton size="sm" @click="loadWallpapers">{{ t("common.retry") }}</AppButton>
            </div>
            <p v-else-if="!wallpapersLoading && !wallpapersFailed && wallpapers.length === 0" class="text-meta text-muted">
              {{ t("settings.wallpaperLibraryEmpty") }}
            </p>
            <div v-else-if="wallpapers.length" class="grid grid-cols-3 gap-2 sm:grid-cols-4">
              <div
                v-for="item in wallpapers"
                :key="item.id"
                class="relative overflow-hidden rounded-xl border transition-colors"
                :class="
                  item.active
                    ? 'border-accent ring-2 ring-accent/30'
                    : 'border-line/60 hover:border-accent/50'
                "
              >
                <button
                  type="button"
                  class="block aspect-video w-full bg-canvas disabled:opacity-60"
                  :aria-label="`${t('settings.wallpaperSelect')} ${item.id.slice(0, 6)}`"
                  :aria-pressed="item.active"
                  :disabled="wallpaperBusy || wallpaperDeleting !== null"
                  @click="selectUploadedWallpaper(item)"
                >
                  <img
                    :src="item.url"
                    alt=""
                    class="h-full w-full object-cover"
                    loading="lazy"
                    decoding="async"
                  />
                </button>
                <span
                  v-if="item.active"
                  class="pointer-events-none absolute left-1.5 top-1.5 rounded-full bg-accent px-1.5 py-0.5 text-micro font-medium"
                  :style="{ color: 'rgb(var(--color-on-accent))' }"
                >
                  {{ t("settings.wallpaperActive") }}
                </span>
                <button
                  type="button"
                  class="absolute right-1.5 top-1.5 grid h-7 w-7 place-items-center rounded-full bg-black/60 text-body leading-none text-white transition-colors hover:bg-danger disabled:opacity-50"
                  :aria-label="`${t('settings.wallpaperDelete')} ${item.id.slice(0, 6)}`"
                  :title="t('settings.wallpaperDelete')"
                  :disabled="wallpaperDeleting !== null"
                  @click="deleteUploadedWallpaper(item)"
                >
                  ×
                </button>
              </div>
            </div>
          </div>
          <div
            v-if="customWallpaper"
            class="relative h-32 overflow-hidden rounded-xl border border-line/60 bg-canvas"
          >
            <img
              :src="customWallpaper"
              alt=""
              class="h-full w-full"
              :style="{
                filter: `blur(${customWallpaperBlur}px)`,
                opacity: customWallpaperOpacity / 100,
                objectFit: customWallpaperFit === 'contain' ? 'contain' : 'cover',
              }"
            />
            <div
              class="pointer-events-none absolute inset-0"
              :style="{ backgroundColor: `rgb(var(--color-canvas) / ${customWallpaperDim / 100})` }"
              aria-hidden="true"
            ></div>
          </div>
          <div
            v-if="customWallpaper"
            class="grid gap-3 rounded-xl border border-line/50 bg-panel/50 p-3 sm:grid-cols-2"
          >
            <label class="block text-meta text-fg2">
              <span class="flex items-center justify-between gap-2">
                <span>{{ t("settings.wallpaperCustomBlur") }}</span>
                <span class="tabular-nums text-muted">{{ customWallpaperBlur }}px</span>
              </span>
              <input
                type="range"
                min="0"
                max="24"
                step="1"
                class="mt-2 w-full accent-accent"
                :value="customWallpaperBlur"
                :aria-label="t('settings.wallpaperCustomBlur')"
                @input="setCustomWallpaperBlur(Number(($event.target as HTMLInputElement).value))"
                @change="persistCustomWallpaperOptions"
              />
            </label>
            <label class="block text-meta text-fg2">
              <span class="flex items-center justify-between gap-2">
                <span>{{ t("settings.wallpaperCustomOpacity") }}</span>
                <span class="tabular-nums text-muted">{{ customWallpaperOpacity }}%</span>
              </span>
              <input
                type="range"
                min="10"
                max="100"
                step="5"
                class="mt-2 w-full accent-accent"
                :value="customWallpaperOpacity"
                :aria-label="t('settings.wallpaperCustomOpacity')"
                @input="setCustomWallpaperOpacity(Number(($event.target as HTMLInputElement).value))"
                @change="persistCustomWallpaperOptions"
              />
            </label>
            <label class="block text-meta text-fg2">
              <span class="flex items-center justify-between gap-2">
                <span>{{ t("settings.wallpaperCustomDim") }}</span>
                <span class="tabular-nums text-muted">{{ customWallpaperDim }}%</span>
              </span>
              <input
                type="range"
                min="0"
                max="80"
                step="5"
                class="mt-2 w-full accent-accent"
                :value="customWallpaperDim"
                :aria-label="t('settings.wallpaperCustomDim')"
                @input="setCustomWallpaperDim(Number(($event.target as HTMLInputElement).value))"
                @change="persistCustomWallpaperOptions"
              />
            </label>
            <div>
              <label class="label" for="settings-wallpaper-fit">{{ t("settings.wallpaperCustomFit") }}</label>
              <select
                id="settings-wallpaper-fit"
                class="input !min-h-10"
                :value="customWallpaperFit"
                @change="onCustomFitChange(($event.target as HTMLSelectElement).value as ChatWallpaperFit)"
              >
                <option value="cover">{{ t("settings.wallpaperCustomFitCover") }}</option>
                <option value="contain">{{ t("settings.wallpaperCustomFitContain") }}</option>
                <option value="tile">{{ t("settings.wallpaperCustomFitTile") }}</option>
              </select>
            </div>
            <div class="flex items-center justify-end sm:col-span-2">
              <button
                type="button"
                class="text-meta text-muted transition-colors hover:text-fg"
                @click="resetCustomWallpaper"
              >
                {{ t("settings.wallpaperCustomReset") }}
              </button>
            </div>
          </div>
          <p v-if="wallpaperError" class="text-meta text-danger" role="alert">{{ wallpaperError }}</p>
        </div>
        <div>
          <label class="label" for="settings-density">{{ t("settings.chatDensity") }}</label>
          <select
            id="settings-density"
            :value="density"
            class="input min-h-[44px] sm:min-h-control-lg"
            @change="onDensityChange(($event.target as HTMLSelectElement).value as ChatDensity)"
          >
            <option value="comfortable">{{ t("settings.densityComfortable") }}</option>
            <option value="compact">{{ t("settings.densityCompact") }}</option>
          </select>
        </div>
      </div>
    </section>

    <section
      v-else-if="active === 'telegram'"
      role="tabpanel"
      :aria-label="t('settings.tabTelegram')"
      class="workspace-form grid gap-4"
    >
      <div class="card space-y-3">
        <div class="flex items-center gap-1.5">
          <h3 class="text-body font-semibold">{{ t("settings.credentials") }}</h3>
          <InfoTip :content="t('settings.secretsHint')" />
        </div>
        <div class="grid gap-3 sm:grid-cols-2">
          <div class="sm:col-span-2">
            <label class="label flex flex-wrap items-baseline justify-between gap-x-2" for="settings-bot-token">
              <span>Bot Token</span>
              <span class="font-normal text-muted">{{ t("settings.current") }}: {{ masked.bot_token || t("common.unset") }}</span>
            </label>
            <input
              id="settings-bot-token"
              v-model="secrets.bot_token"
              class="input font-mono"
              :placeholder="t('common.keepBlank')"
              autocomplete="off"
              spellcheck="false"
            />
          </div>
          <div>
            <label class="label flex flex-wrap items-baseline justify-between gap-x-2" for="settings-api-id">
              <span>api_id</span>
              <span class="font-normal text-muted">{{ t("settings.current") }}: {{ masked.api_id || t("common.unset") }}</span>
            </label>
            <input
              id="settings-api-id"
              v-model="secrets.api_id"
              class="input font-mono"
              :placeholder="t('common.keepBlank')"
              autocomplete="off"
              spellcheck="false"
            />
          </div>
          <div>
            <label class="label flex flex-wrap items-baseline justify-between gap-x-2" for="settings-api-hash">
              <span>api_hash</span>
              <span class="font-normal text-muted">{{ t("settings.current") }}: {{ masked.api_hash || t("common.unset") }}</span>
            </label>
            <input
              id="settings-api-hash"
              v-model="secrets.api_hash"
              class="input font-mono"
              :placeholder="t('common.keepBlank')"
              autocomplete="off"
              spellcheck="false"
            />
          </div>
        </div>
        <div class="flex flex-wrap gap-2">
          <AppButton variant="primary" :disabled="savingSecrets || !secretsDirty" :loading="savingSecrets" @click="saveSecrets">
            {{ savingSecrets ? t("common.saving") : t("settings.saveSecrets") }}
          </AppButton>
          <AppButton @click="runTest">{{ t("settings.test") }}</AppButton>
        </div>
      </div>

      <div class="card space-y-2">
        <div class="flex items-center gap-1.5">
          <h3 class="text-body font-semibold">{{ t("settings.officialFallbackTitle") }}</h3>
          <InfoTip :content="t('settings.officialFallbackHint')" />
        </div>
        <label class="flex items-start gap-2 text-body text-fg2">
          <input
            v-model="plain.allow_official_fallback"
            type="checkbox"
            class="mt-1 h-4 w-4 accent-accent"
            @change="saveOfficialFallback"
          />
          <span>{{ t("settings.officialFallbackLabel") }}</span>
        </label>
        <div v-if="testResult?.official_fallback" class="rounded-lg bg-warning/10 px-2 py-1 text-meta text-warning">
          {{ t("settings.officialFallbackActive") }}
        </div>
      </div>

      <div class="card space-y-3">
        <div class="flex items-center gap-1.5">
          <h3 class="text-body font-semibold">{{ t("settings.proxy") }}</h3>
          <InfoTip :content="t('settings.proxyHint')" />
        </div>
        <div>
          <label class="label flex flex-wrap items-baseline gap-x-2" for="settings-proxy">
            <span class="sr-only">{{ t("settings.proxy") }}</span>
            <span>{{ t("settings.current") }}: {{ masked.proxy_display || masked.proxy_url || t("common.unset") }}</span>
          </label>
          <input
            id="settings-proxy"
            v-model="proxyUrl"
            class="input font-mono"
            :placeholder="t('settings.proxyPlaceholder')"
            autocomplete="off"
            spellcheck="false"
          />
        </div>
        <div class="flex flex-wrap gap-2">
          <AppButton variant="primary" :disabled="savingProxy || !proxyUrl.trim()" :loading="savingProxy" @click="saveProxy">
            {{ t("settings.saveProxy") }}
          </AppButton>
          <AppButton :disabled="savingProxy || testingProxy || !proxyUrl.trim()" :loading="testingProxy" @click="testProxyDraft">
            {{ testingProxy ? t("common.loading") : t("settings.testProxyButton") }}
          </AppButton>
          <AppButton :disabled="savingProxy" @click="clearProxy">
            {{ t("settings.clearProxy") }}
          </AppButton>
        </div>
        <p v-if="proxyTestResult" class="text-meta" :class="proxyTestResult.ok ? 'text-success' : 'text-danger'">
          {{ proxyTestResult.ok ? t("settings.proxyTestOk", { status: proxyTestResult.http_status }) : (proxyTestResult.error || t("settings.proxyTestFailed")) }}
        </p>
        <div v-if="testResult" class="space-y-1 rounded-lg border border-line/70 bg-panel2/60 p-2 text-meta">
          <div class="flex justify-between gap-2">
            <span class="text-muted">{{ t("settings.testToken") }}</span>
            <span :class="testResult.bot_token ? 'text-success' : 'text-danger'">
              {{ testResult.bot_token ? t("settings.testConfigured") : t("settings.testMissing") }}
            </span>
          </div>
          <div class="flex justify-between gap-2">
            <span class="text-muted">{{ t("settings.testApi") }}</span>
            <span :class="testResult.api_credentials ? 'text-success' : 'text-danger'">
              {{ testResult.api_credentials ? t("settings.testConfigured") : t("settings.testMissing") }}
            </span>
          </div>
          <div class="flex justify-between gap-2">
            <span class="text-muted">{{ t("settings.testBotApi") }}</span>
            <span :class="testResult.bot_api_running ? 'text-success' : 'text-danger'">
              {{ testResult.bot_api_running ? t("settings.testOk") : t("settings.testFail") }}
            </span>
          </div>
          <div class="flex justify-between gap-2">
            <span class="text-muted">{{ t("settings.testProxy") }}</span>
            <span :class="testResult.proxy_configured ? 'text-success' : 'text-muted'">
              {{ testResult.proxy_configured ? t("settings.testConfigured") : t("settings.testMissing") }}
            </span>
          </div>
          <div class="flex justify-between gap-2">
            <span class="text-muted">{{ t("settings.testProxychains") }}</span>
            <span :class="testResult.proxychains_present ? 'text-success' : 'text-danger'">
              {{ testResult.proxychains_present ? t("settings.testOk") : t("settings.testMissing") }}
            </span>
          </div>
          <div class="flex justify-between gap-2 border-t border-line pt-1">
            <span class="text-muted">{{ t("settings.testTelegram") }}</span>
            <span :class="testResult.telegram_ok ? 'text-success' : 'text-danger'">
              {{ testResult.telegram_ok ? t("settings.testOk") : t("settings.testFail") }}
            </span>
          </div>
          <div v-if="testResult.mode" class="text-muted">
            {{ t("settings.testModeLine", { mode: testResult.mode, api: testResult.api_base }) }}
          </div>
          <div v-if="testResult.download_limit_note" class="text-warning">
            {{ testResult.download_limit_note }}
          </div>
          <div v-if="testResult.bot_username" class="text-muted">
            {{ t("settings.testUsername") }}: @{{ testResult.bot_username }}
          </div>
          <div v-if="testResult.telegram_error" class="break-words text-danger">
            {{ testResult.telegram_error }}
          </div>
          <div v-if="testResult.bot_api_error" class="space-y-1 border-t border-line pt-1">
            <div class="text-muted">{{ t("settings.testBotApiError") }}</div>
            <div class="whitespace-pre-wrap break-words text-danger">
              {{ testResult.bot_api_error }}
            </div>
            <div v-if="testResult.bot_api_log" class="break-all text-muted">
              {{ t("settings.testBotApiLog") }}: {{ testResult.bot_api_log }}
            </div>
          </div>
          <div v-if="testResult.error" class="break-words text-danger">{{ testResult.error }}</div>
          <div class="flex flex-wrap gap-2 border-t border-line pt-2">
            <button type="button" class="text-meta text-accent transition-colors hover:underline" @click="openLog('uvicorn')">
              {{ t("logs.openUvicorn") }}
            </button>
            <button type="button" class="text-meta text-accent transition-colors hover:underline" @click="openLog('bot-api')">
              {{ t("logs.openBotApi") }}
            </button>
            <button type="button" class="text-meta text-accent transition-colors hover:underline" @click="openLog('supervisord')">
              {{ t("logs.openSupervisord") }}
            </button>
          </div>
        </div>
      </div>

    </section>

    <section
      v-else-if="active === 'media'"
      role="tabpanel"
      :aria-label="t('settings.tabMedia')"
      class="workspace-form"
    >
      <div class="card space-y-4">
        <div class="flex items-center gap-2">
          <h3 class="text-body font-semibold">{{ t("settings.mediaTitle") }}</h3>
          <span v-if="mediaDirty" class="chip border-warning/40 bg-warning/10 text-warning">{{ t("settings.unsaved") }}</span>
        </div>
        <div class="grid gap-3 md:grid-cols-2">
          <div>
            <div class="mb-1 flex items-center gap-1.5">
              <label class="label mb-0" for="settings-max-file">{{ t("settings.maxFile") }}</label>
              <InfoTip :content="t('settings.maxFileHint')" />
            </div>
            <input
              id="settings-max-file"
              v-model.number="plain.max_file_size_mb"
              type="number"
              min="0"
              class="input"
            />
          </div>
          <div>
            <div class="mb-1 flex items-center gap-1.5">
              <label class="label mb-0" for="settings-local-max-files">{{ t("settings.localUploadMaxFiles") }}</label>
              <InfoTip :content="t('settings.localUploadHint')" />
            </div>
            <input
              id="settings-local-max-files"
              v-model.number="plain.local_upload_max_files"
              type="number"
              min="1"
              max="50"
              class="input"
            />
          </div>
          <div>
            <div class="mb-1 flex items-center gap-1.5">
              <label class="label mb-0" for="settings-local-max-file">{{ t("settings.localUploadMaxFileMb") }}</label>
              <InfoTip :content="t('settings.localUploadHint')" />
            </div>
            <input
              id="settings-local-max-file"
              v-model.number="plain.local_upload_max_file_mb"
              type="number"
              min="0"
              class="input"
            />
          </div>
          <div>
            <div class="mb-1 flex items-center gap-1.5">
              <label class="label mb-0" for="settings-local-max-total">{{ t("settings.localUploadMaxTotalMb") }}</label>
              <InfoTip :content="t('settings.localUploadHint')" />
            </div>
            <input
              id="settings-local-max-total"
              v-model.number="plain.local_upload_max_total_mb"
              type="number"
              min="0"
              class="input"
            />
          </div>
          <div>
            <label class="label" for="settings-thumb-max">{{ t("settings.thumbMaxPx") }}</label>
            <input
              id="settings-thumb-max"
              v-model.number="plain.thumb_max_px"
              type="number"
              min="0"
              class="input"
            />
          </div>
          <div>
            <label class="label" for="settings-sticker-format">{{ t("settings.stickerFormat") }}</label>
            <select id="settings-sticker-format" v-model="plain.sticker_format" class="input">
              <option value="webp">{{ t("settings.stickerWebp") }}</option>
              <option value="gif">{{ t("settings.stickerGif") }}</option>
            </select>
          </div>
          <div>
            <label class="label" for="settings-download-concurrency">
              {{ t("settings.downloadConcurrency") }}
            </label>
            <input
              id="settings-download-concurrency"
              v-model.number="plain.download_concurrency"
              type="number"
              min="1"
              class="input"
            />
          </div>
          <div>
            <label class="label" for="settings-source-download-concurrency">
              {{ t("settings.sourceDownloadConcurrency") }}
            </label>
            <input
              id="settings-source-download-concurrency"
              v-model.number="plain.source_download_concurrency"
              type="number"
              min="1"
              max="16"
              class="input"
            />
          </div>
          <div>
            <label class="label" for="settings-transcode-concurrency">
              {{ t("settings.transcodeConcurrency") }}
            </label>
            <input
              id="settings-transcode-concurrency"
              v-model.number="plain.transcode_concurrency"
              type="number"
              min="1"
              class="input"
            />
          </div>
          <div>
            <label class="label" for="settings-ffmpeg-threads">{{ t("settings.ffmpegThreads") }}</label>
            <input
              id="settings-ffmpeg-threads"
              v-model.number="plain.ffmpeg_threads"
              type="number"
              min="0"
              class="input"
            />
          </div>
          <div>
            <label class="label" for="settings-job-timeout">{{ t("settings.jobTimeout") }}</label>
            <input
              id="settings-job-timeout"
              v-model.number="plain.job_timeout_seconds"
              type="number"
              min="0"
              class="input"
            />
          </div>
          <div>
            <label class="label" for="settings-max-disk">{{ t("settings.maxDiskMb") }}</label>
            <input
              id="settings-max-disk"
              v-model.number="plain.max_disk_mb"
              type="number"
              min="0"
              class="input"
            />
          </div>
          <div>
            <label class="label" for="settings-tmp-ttl">{{ t("settings.tmpTtlHours") }}</label>
            <input
              id="settings-tmp-ttl"
              v-model.number="plain.tmp_ttl_hours"
              type="number"
              min="0"
              class="input"
            />
          </div>
        </div>
        <div class="border-t border-line pt-3">
          <label class="flex items-start gap-2.5 text-body text-fg2">
            <input
              id="settings-mask-all-media"
              v-model="plain.mask_all_media"
              type="checkbox"
              class="mt-1 h-4 w-4 shrink-0 accent-accent"
            />
            <span class="min-w-0">
              <span class="block font-medium text-fg">{{ t("settings.maskAllMedia") }}</span>
              <span class="mt-0.5 block text-meta leading-5 text-muted">
                {{ t("settings.maskAllMediaHint") }}
              </span>
            </span>
          </label>
        </div>
        <div class="flex items-center gap-2">
          <AppButton variant="primary" :disabled="savingMedia || !mediaDirty" :loading="savingMedia" @click="saveMedia">
            {{ savingMedia ? t("common.saving") : t("settings.save") }}
          </AppButton>
          <button v-if="mediaDirty" type="button" class="text-meta text-muted transition-colors hover:text-fg" @click="resetMedia">
            {{ t("settings.discard") }}
          </button>
        </div>
      </div>
    </section>

    <section
      v-else-if="active === 'storage'"
      role="tabpanel"
      :aria-label="t('settings.tabStorage')"
      class="workspace-form grid items-start gap-4"
    >

      <div class="card overflow-hidden p-0">
        <div class="toolbar">
          <h3 class="toolbar-title">{{ t("settings.storageTitle") }}</h3>
          <div class="toolbar-actions">
            <button
              type="button"
              class="text-meta text-accent transition-colors hover:underline disabled:opacity-50"
              :disabled="storageLoading"
              @click="loadStorage"
            >
              {{ t("common.refresh") }}
            </button>
          </div>
        </div>
        <div class="space-y-3 p-3">
          <div v-if="storageLoading" class="py-4 text-center text-meta text-muted">
            {{ t("common.loading") }}
          </div>
          <div v-else-if="storageFailed" class="py-4 text-center text-meta">
            <p class="text-danger">{{ t("settings.storageLoadFailed") }}</p>
            <button type="button" class="btn-ghost mt-2" @click="loadStorage">
              {{ t("common.retry") }}
            </button>
          </div>
          <template v-else-if="storage">
            <div class="flex min-w-0 items-center justify-between gap-3 rounded-lg border border-line/70 bg-panel2/35 px-3 py-2 text-meta">
              <span class="shrink-0 text-muted">{{ t("settings.storageDataDir") }}</span>
              <span class="flex min-w-0 items-center gap-2">
                <code class="min-w-0 truncate font-mono text-fg2" :title="storage.data_dir || ''">
                  {{ storage.data_dir || t("common.unknown") }}
                </code>
                <button
                  v-if="storage.data_dir"
                  type="button"
                  class="shrink-0 rounded-md px-1.5 py-0.5 text-caption font-medium text-accent transition-colors hover:bg-accent/10"
                  @click="copyStoragePath"
                >
                  {{ t("settings.copyPath") }}
                </button>
              </span>
            </div>
            <dl class="grid grid-cols-2 gap-2 md:grid-cols-4">
              <div class="rounded-lg border border-line/70 bg-panel2/35 p-3">
                <dt class="text-meta text-muted">{{ t("settings.storageDb") }}</dt>
                <dd class="mt-1 text-body font-semibold tabular-nums text-fg">
                  {{ formatBytes(storage.db_bytes) }}
                </dd>
              </div>
              <div class="rounded-lg border border-line/70 bg-panel2/35 p-3">
                <dt class="text-meta text-muted">{{ t("settings.storageMedia") }}</dt>
                <dd class="mt-1 text-body font-semibold tabular-nums text-fg">
                  {{ formatBytes(storage.media_bytes) }}
                </dd>
                <dd class="mt-0.5 text-caption text-muted">
                  {{ t("settings.storageMediaCount") }}: {{ storage.media_count }}
                </dd>
              </div>
              <div class="rounded-lg border border-line/70 bg-panel2/35 p-3">
                <dt class="text-meta text-muted">{{ t("settings.storageBackups") }}</dt>
                <dd class="mt-1 text-body font-semibold tabular-nums text-fg">
                  {{ formatBytes(storage.backups_bytes) }}
                </dd>
                <dd class="mt-0.5 text-caption text-muted">
                  {{ t("settings.backupCount", { count: storage.backups_count }) }}
                </dd>
              </div>
              <div class="rounded-lg border border-line/70 bg-panel2/35 p-3">
                <dt class="text-meta text-muted">{{ t("settings.storageDisk") }}</dt>
                <dd class="mt-1 text-body font-semibold tabular-nums text-fg">
                  {{ formatBytes(storageFree(storage)) }}
                </dd>
                <dd class="mt-0.5 text-caption text-muted">
                  {{ t("settings.diskUsage", { free: formatBytes(storageFree(storage)), total: formatBytes(storageTotal(storage)) }) }}
                </dd>
              </div>
            </dl>
            <div class="space-y-1">
              <div class="flex items-center justify-between text-caption text-muted">
                <span>{{ t("settings.storageDisk") }}</span>
                <span class="tabular-nums">{{ storageUsedPercent(storage) }}%</span>
              </div>
              <div
                class="h-2 overflow-hidden rounded-full bg-panel2"
                role="progressbar"
                :aria-valuenow="storageUsedPercent(storage)"
                aria-valuemin="0"
                aria-valuemax="100"
                :aria-label="t('settings.storageDisk')"
              >
                <div
                  class="h-full rounded-full bg-accent transition-[width] duration-300"
                  :style="{ width: `${storageUsedPercent(storage)}%` }"
                ></div>
              </div>
            </div>
          </template>
        </div>
      </div>

      <div class="card overflow-hidden p-0">
        <div class="toolbar">
          <div class="flex min-w-0 items-center gap-1.5">
            <h3 class="toolbar-title">{{ t("settings.storageReportTitle") }}</h3>
            <InfoTip :content="t('settings.storageReportHint')" />
          </div>
          <div class="toolbar-actions">
            <AppButton
              size="sm"
              :loading="storageReportLoading"
              :disabled="storageReportLoading || storageGcBusy"
              @click="scanStorage"
            >
              {{ storageReportLoading ? t("common.loading") : t("settings.storageScan") }}
            </AppButton>
            <AppButton
              variant="danger"
              size="sm"
              :loading="storageGcBusy"
              :disabled="storageGcBusy || storageReportLoading || storageOrphanCount === 0"
              @click="runStorageGc"
            >
              {{ storageGcBusy ? t("common.loading") : t("settings.storageGcApply") }}
            </AppButton>
          </div>
        </div>
        <div class="space-y-3 p-3">
          <p v-if="storageGcError" class="text-meta text-danger" role="alert">
            {{ storageGcError }}
          </p>
          <div v-if="storageReportLoading" class="py-4 text-center text-meta text-muted">
            {{ t("common.loading") }}
          </div>
          <div v-else-if="storageReportFailed" class="py-4 text-center text-meta">
            <p class="text-danger">{{ t("settings.storageScanFailed") }}</p>
            <button type="button" class="btn-ghost mt-2" @click="scanStorage">
              {{ t("common.retry") }}
            </button>
          </div>
          <template v-else-if="storageReport">
            <p
              v-if="storageGcResult && storageGcResult.dry_run"
              class="rounded-lg bg-panel2 px-3 py-2 text-meta text-fg2"
            >
              {{
                t("settings.storageDryRunSummary", {
                  scanned: storageGcResult.scanned,
                  orphans: storageGcResult.orphans ? storageGcResult.orphans.orphan : 0,
                  thumbs: storageGcResult.thumbs ? storageGcResult.thumbs.orphan : 0,
                  bytes: formatBytes(storageReclaimableBytes),
                })
              }}
            </p>
            <p
              v-else-if="storageGcResult"
              class="rounded-lg bg-success/10 px-3 py-2 text-meta text-success"
            >
              {{
                t("settings.storageGcResult", {
                  deleted: storageGcResult.deleted,
                  bytes: formatBytes(storageGcResult.freed_bytes),
                })
              }}
            </p>

            <div>
              <h4 class="text-meta font-medium text-fg2">
                {{ t("settings.storageDuplicatesTitle") }}
              </h4>
              <p
                v-if="storageReport.duplicates.length === 0"
                class="mt-1 text-meta text-muted"
              >
                {{ t("settings.storageDuplicatesEmpty") }}
              </p>
              <div v-else class="mt-1 overflow-x-auto">
                <table
                  class="data-table min-w-[520px]"
                  :aria-label="t('settings.storageDuplicatesTitle')"
                >
                  <thead>
                    <tr>
                      <th>{{ t("settings.storageDupType") }}</th>
                      <th>{{ t("settings.storageDupKey") }}</th>
                      <th>{{ t("settings.storageDupCount") }}</th>
                      <th>{{ t("settings.storageDupReclaimable") }}</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="group in storageReport.duplicates" :key="`${group.type}:${group.key}`">
                      <td class="whitespace-nowrap">
                        {{
                          group.type === "sha256"
                            ? t("settings.storageDupSha256")
                            : t("settings.storageDupUniqueId")
                        }}
                      </td>
                      <td class="max-w-[220px] truncate font-mono text-meta" :title="group.key">
                        {{ group.key }}
                      </td>
                      <td>{{ group.count }}</td>
                      <td class="whitespace-nowrap">{{ formatBytes(group.reclaimable_bytes) }}</td>
                    </tr>
                  </tbody>
                </table>
                <p class="mt-1 text-meta text-muted">
                  {{
                    t("settings.storageDupSummary", {
                      groups: storageReport.duplicate_group_count,
                      items: storageReport.duplicate_item_count,
                      bytes: formatBytes(storageReport.duplicate_reclaimable_bytes),
                    })
                  }}
                </p>
              </div>
            </div>

            <div class="grid gap-3 md:grid-cols-2">
              <div class="rounded-lg border border-line/70 p-2">
                <h4 class="text-meta font-medium text-fg2">
                  {{ t("settings.storageOrphanBlobsTitle") }}
                </h4>
                <p class="mt-1 text-meta text-muted">
                  {{
                    t("settings.storageOrphanSummary", {
                      count: storageReport.orphan_blobs.orphan,
                      bytes: formatBytes(storageReport.orphan_blobs.orphan_bytes),
                    })
                  }}
                </p>
                <ul
                  v-if="storageReport.orphan_blobs.items.length"
                  class="mt-1 max-h-40 overflow-y-auto text-meta"
                >
                  <li
                    v-for="item in storageReport.orphan_blobs.items"
                    :key="item.name"
                    class="flex items-center justify-between gap-2 py-0.5"
                  >
                    <span class="min-w-0 truncate font-mono text-meta" :title="item.name">
                      {{ item.name }}
                    </span>
                    <span class="shrink-0 text-muted">{{ formatBytes(item.size) }}</span>
                  </li>
                </ul>
                <p v-else class="mt-1 text-meta text-muted">
                  {{ t("settings.storageOrphanEmpty") }}
                </p>
              </div>

              <div class="rounded-lg border border-line/70 p-2">
                <h4 class="text-meta font-medium text-fg2">
                  {{ t("settings.storageOrphanThumbsTitle") }}
                </h4>
                <p class="mt-1 text-meta text-muted">
                  {{
                    t("settings.storageOrphanSummary", {
                      count: storageReport.orphan_thumbs.orphan,
                      bytes: formatBytes(storageReport.orphan_thumbs.orphan_bytes),
                    })
                  }}
                </p>
                <ul
                  v-if="storageReport.orphan_thumbs.items.length"
                  class="mt-1 max-h-40 overflow-y-auto text-meta"
                >
                  <li
                    v-for="item in storageReport.orphan_thumbs.items"
                    :key="item.name"
                    class="flex items-center justify-between gap-2 py-0.5"
                  >
                    <span class="min-w-0 truncate font-mono text-meta" :title="item.name">
                      {{ item.name }}
                    </span>
                    <span class="shrink-0 text-muted">{{ formatBytes(item.size) }}</span>
                  </li>
                </ul>
                <p v-else class="mt-1 text-meta text-muted">
                  {{ t("settings.storageOrphanEmpty") }}
                </p>
              </div>
            </div>
          </template>
        </div>
      </div>

      <div class="card overflow-hidden p-0">
        <div class="toolbar">
          <div class="flex min-w-0 items-center gap-1.5">
            <h3 class="toolbar-title">{{ t("settings.trashRetentionTitle") }}</h3>
            <span v-if="trashDirty" class="chip border-warning/40 bg-warning/10 text-warning">
              {{ t("settings.unsaved") }}
            </span>
            <InfoTip :content="t('settings.trashRetentionHint')" />
          </div>
          <div class="toolbar-actions">
            <button
              type="button"
              class="text-meta text-accent transition-colors hover:underline disabled:opacity-50"
              :disabled="trashPreviewLoading"
              @click="loadTrashPurgePreview"
            >
              {{ t("common.refresh") }}
            </button>
          </div>
        </div>
        <div class="space-y-3 p-3">
          <div class="flex flex-col gap-3 sm:flex-row sm:items-end">
            <div class="min-w-0 flex-1">
              <label class="label" for="settings-trash-retention">
                {{ t("settings.trashRetentionDays") }}
              </label>
              <input
                id="settings-trash-retention"
                v-model.number="plain.trash_retention_days"
                type="number"
                min="0"
                max="3650"
                inputmode="numeric"
                class="input"
              />
            </div>
            <div class="flex items-center gap-2">
              <AppButton
                variant="primary"
                :disabled="savingTrashSettings || !trashDirty"
                :loading="savingTrashSettings"
                @click="saveTrashSettings"
              >
                {{ savingTrashSettings ? t("common.saving") : t("settings.save") }}
              </AppButton>
              <button
                v-if="trashDirty"
                type="button"
                class="text-meta text-muted transition-colors hover:text-fg"
                @click="resetTrash"
              >
                {{ t("settings.discard") }}
              </button>
            </div>
          </div>
          <p class="text-meta text-muted">{{ t("settings.trashRetentionZeroHint") }}</p>
          <div v-if="trashPreviewLoading" class="py-2 text-center text-meta text-muted">
            {{ t("common.loading") }}
          </div>
          <div v-else-if="trashPreviewFailed" class="py-2 text-center text-meta">
            <p class="text-danger">{{ t("settings.trashPurgeLoadFailed") }}</p>
            <button type="button" class="btn-ghost mt-2" @click="loadTrashPurgePreview">
              {{ t("common.retry") }}
            </button>
          </div>
          <template v-else-if="trashPreview">
            <p
              v-if="trashPreview.retention_days === 0"
              class="rounded-lg bg-panel2 px-3 py-2 text-meta text-muted"
            >
              {{ t("settings.trashPurgeDisabled") }}
            </p>
            <div
              v-else
              class="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-panel2 px-3 py-2"
            >
              <span class="text-meta text-fg2">
                {{ t("settings.trashPurgeCandidates", { count: trashPreview.candidates }) }}
              </span>
              <AppButton
                variant="danger"
                size="sm"
                :loading="trashPurgeBusy"
                :disabled="trashPurgeBusy || trashPreview.candidates === 0"
                @click="runTrashPurge"
              >
                {{ trashPurgeBusy ? t("common.loading") : t("settings.trashPurgeNow") }}
              </AppButton>
            </div>
            <p
              v-if="trashPreview.retention_days > 0 && trashPreview.candidates === 0"
              class="text-meta text-muted"
            >
              {{ t("settings.trashPurgeEmpty") }}
            </p>
            <p v-if="trashPurgeError" class="text-meta text-danger" role="alert">
              {{ trashPurgeError }}
            </p>
          </template>
        </div>
      </div>

      <div class="card overflow-hidden p-0">
        <div class="toolbar">
          <h3 class="toolbar-title">{{ t("settings.storageSourcesTitle") }}</h3>
        </div>
        <div v-if="storageLoading" class="py-4 text-center text-meta text-muted">
          {{ t("common.loading") }}
        </div>
        <div v-else-if="storageFailed" class="py-4 text-center text-meta">
          <p class="text-danger">{{ t("settings.storageLoadFailed") }}</p>
          <button type="button" class="btn-ghost mt-2" @click="loadStorage">
            {{ t("common.retry") }}
          </button>
        </div>
        <p
          v-else-if="!storage || !storage.sources || storage.sources.length === 0"
          class="py-4 text-center text-meta text-muted"
        >
          {{ t("settings.storageSourcesEmpty") }}
        </p>
        <div v-else class="overflow-x-auto">
          <table
            class="data-table min-w-[560px]"
            :aria-label="t('settings.storageSourcesTitle')"
          >
            <thead>
              <tr>
                <th>{{ t("settings.storageSourceTitle") }}</th>
                <th>{{ t("settings.storageSourceChatId") }}</th>
                <th>{{ t("settings.storageSourceMessages") }}</th>
                <th>{{ t("settings.storageSourceMedia") }}</th>
                <th>{{ t("settings.storageSourceBytes") }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="source in visibleSources" :key="source.tg_chat_id">
                <td class="max-w-[260px] truncate" :title="source.title || ''">
                  {{ source.title || `#${source.tg_chat_id}` }}
                </td>
                <td class="font-mono text-meta text-muted">{{ source.tg_chat_id }}</td>
                <td>{{ source.message_count }}</td>
                <td>{{ source.media_count }}</td>
                <td>{{ formatBytes(source.media_bytes) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div
          v-if="storage && storage.sources && storage.sources.length > 5"
          class="flex justify-center border-t border-line/60 px-3 py-2"
        >
          <button
            type="button"
            class="text-meta font-medium text-accent transition-colors hover:underline"
            @click="sourcesExpanded = !sourcesExpanded"
          >
            {{
              sourcesExpanded
                ? t("settings.showFewerSources")
                : t("settings.showAllSources", { count: storage.sources.length })
            }}
          </button>
        </div>
      </div>

      <div class="card overflow-hidden p-0">
        <div class="toolbar">
          <div class="flex min-w-0 items-center gap-1.5">
            <h3 class="toolbar-title">{{ t("settings.exportTitle") }}</h3>
            <InfoTip :content="t('settings.exportHint')" />
          </div>
        </div>
        <div class="flex flex-wrap gap-2 p-3">
          <button class="btn-ghost" :disabled="exporting" @click="exportSettings">
            {{ exporting ? t("common.loading") : t("settings.export") }}
          </button>
          <button class="btn-ghost" :disabled="importing" @click="pickImport">
            {{ importing ? t("common.loading") : t("settings.import") }}
          </button>
          <input
            ref="fileInput"
            type="file"
            accept="application/json,.json"
            class="hidden"
            @change="onImportFile"
          />
        </div>
      </div>
    </section>

    <section
      v-else-if="active === 'backup'"
      role="tabpanel"
      :aria-label="t('settings.tabBackup')"
      class="workspace-form grid items-start gap-4"
    >
      <div class="card overflow-hidden p-0">
        <div class="toolbar">
          <h3 class="toolbar-title">{{ t("settings.backupsTitle") }}</h3>
          <div class="toolbar-actions">
            <button
              type="button"
              class="text-meta text-accent transition-colors hover:underline disabled:opacity-50"
              :disabled="backupsLoading"
              @click="loadBackups"
            >
              {{ t("common.refresh") }}
            </button>
          </div>
        </div>
        <div class="space-y-2 p-3">
          <div class="rounded-lg border border-line/70 px-3 py-2 text-meta">
            <p class="text-fg2">
              {{
                lastBackupAt
                  ? t("settings.backupLastSuccess", { time: formatMtime(lastBackupAt) })
                  : t("settings.backupLastSuccessNever")
              }}
            </p>
            <p v-if="lastBackupError" class="mt-1 text-danger" role="alert">
              {{ t("settings.backupLastError", { error: lastBackupError }) }}
            </p>
          </div>
          <form class="flex flex-col gap-2 sm:flex-row sm:items-end" @submit.prevent="createBackup">
            <div class="min-w-0 flex-1">
              <label class="label" for="settings-backup-passphrase">
                {{ t("settings.backupPassphrase") }}
              </label>
              <input
                id="settings-backup-passphrase"
                v-model="backupPassphrase"
                type="password"
                autocomplete="new-password"
                class="input h-11"
                :placeholder="t('settings.backupPassphrasePlaceholder')"
              />
            </div>
            <AppButton
              type="submit"
              variant="primary"
              class="min-h-11"
              :disabled="backupBusy || restoringBackup !== ''"
              :loading="backupBusy"
            >
              {{ backupBusy ? t("settings.backupRunning") : t("settings.backupNow") }}
            </AppButton>
          </form>
          <p class="text-meta text-muted">{{ t("settings.backupPassphraseHint") }}</p>
        </div>
      </div>

      <div class="card overflow-hidden p-0">
        <div class="toolbar">
          <div class="flex min-w-0 items-center gap-1.5">
            <h3 class="toolbar-title">{{ t("settings.backupHistoryTitle") }}</h3>
            <span
              v-if="backups.length"
              class="chip min-h-0 px-2 py-0 text-caption tabular-nums"
            >{{ backups.length }}</span>
          </div>
        </div>
        <div class="space-y-2 p-3">
          <p
            v-if="restorePending"
            class="rounded-lg bg-warning/15 px-3 py-2 text-meta text-warning"
            role="alert"
          >
            {{ restorePending }}
          </p>
          <div
            v-if="restoreTarget"
            ref="restorePanel"
            tabindex="-1"
            class="space-y-3 rounded-lg border border-line p-3 outline-none"
            role="region"
            :aria-label="t('settings.backupPreflightTitle')"
          >
            <div class="flex items-start justify-between gap-3">
              <div class="min-w-0">
                <p class="text-meta font-semibold text-fg2">
                  {{ t("settings.backupPreflightTitle") }}
                </p>
                <p class="truncate font-mono text-meta text-muted" :title="restoreTarget.name">
                  {{ restoreTarget.name }}
                </p>
              </div>
              <button
                type="button"
                class="min-h-11 min-w-11 shrink-0 px-2 text-meta text-muted transition-colors hover:text-fg disabled:opacity-50"
                :disabled="restoreBusy"
                @click="closeRestore"
              >
                {{ t("common.close") }}
              </button>
            </div>

            <form
              v-if="restoreTarget.encrypted && !restorePreflight"
              class="flex flex-col gap-2 sm:flex-row sm:items-center"
              @submit.prevent="runPreflight"
            >
              <input
                ref="restorePasswordInput"
                v-model="restorePassphrase"
                type="password"
                autocomplete="new-password"
                class="input h-11 min-w-0 flex-1"
                :placeholder="t('settings.backupPassphrasePlaceholder')"
                :aria-label="t('settings.backupPassphrase')"
              />
              <AppButton
                type="submit"
                class="min-h-11"
                :loading="preflightLoading"
              >
                {{ t("settings.backupPreflightRun") }}
              </AppButton>
            </form>

            <p v-if="preflightLoading" class="text-meta text-muted">
              {{ t("settings.backupPreflightRunning") }}
            </p>
            <p v-if="preflightError" class="text-meta text-danger" role="alert">
              {{ preflightError }}
            </p>

            <template v-if="restorePreflight">
              <dl class="grid gap-1 text-meta sm:grid-cols-2">
                <div class="flex items-center justify-between gap-3">
                  <dt class="text-muted">{{ t("settings.backupEncrypted") }}</dt>
                  <dd class="text-fg2">
                    {{ restorePreflight.encrypted ? t("settings.backupYes") : t("settings.backupNo") }}
                  </dd>
                </div>
                <div class="flex items-center justify-between gap-3">
                  <dt class="text-muted">{{ t("settings.backupSize") }}</dt>
                  <dd class="text-fg2">{{ formatBytes(restorePreflight.size) }}</dd>
                </div>
                <div class="flex items-center justify-between gap-3">
                  <dt class="text-muted">{{ t("settings.backupPreflightIntegrity") }}</dt>
                  <dd class="text-fg2">
                    {{ restorePreflight.verify?.integrity || t("common.unknown") }}
                  </dd>
                </div>
                <div class="flex items-center justify-between gap-3">
                  <dt class="text-muted">{{ t("settings.backupPreflightConflicts") }}</dt>
                  <dd class="text-fg2">{{ restorePreflight.conflict_count }}</dd>
                </div>
                <div class="flex items-center justify-between gap-3">
                  <dt class="text-muted">{{ t("settings.backupPreflightDiskFree") }}</dt>
                  <dd class="text-fg2">{{ formatBytes(restorePreflight.disk_free) }}</dd>
                </div>
              </dl>
              <p v-if="!restorePreflight.verify_ok" class="text-meta text-danger" role="alert">
                {{ restorePreflight.verify_error || t("settings.backupPreflightVerifyFailed") }}
              </p>
              <ul
                v-if="restorePreflight.conflicts.length"
                class="max-h-32 space-y-1 overflow-y-auto rounded border border-line/70 p-2 text-meta text-muted"
              >
                <li v-for="conflict in restorePreflight.conflicts.slice(0, 20)" :key="conflict">
                  {{ conflict }}
                </li>
              </ul>
              <ul
                v-if="restorePreflight.hot_restore_blockers.length"
                class="space-y-1 rounded border border-danger/40 bg-danger/10 p-2 text-meta text-danger"
                role="alert"
              >
                <li
                  v-for="blocker in restorePreflight.hot_restore_blockers"
                  :key="blocker"
                >
                  {{ blocker }}
                </li>
              </ul>
              <p v-if="restoreProgress" class="text-meta text-fg2" role="status">
                {{
                  t("settings.backupRestoreProgress", {
                    stage: t(`settings.backupStage.${restoreProgress.state}`),
                  })
                }}
                <span v-if="restoreProgress.error" class="text-danger">
                  {{ restoreProgress.error }}
                </span>
              </p>
              <div class="flex flex-wrap items-center gap-2">
                <AppButton
                  type="button"
                  variant="danger"
                  class="min-h-11"
                  :disabled="!restorePreflight.can_restore || restoreBusy"
                  :loading="restoreBusy"
                  @click="confirmRestore"
                >
                  {{ t("settings.backupRestoreNow") }}
                </AppButton>
                <button
                  type="button"
                  class="min-h-11 px-2 text-meta text-muted transition-colors hover:text-fg disabled:opacity-50"
                  :disabled="restoreBusy"
                  @click="closeRestore"
                >
                  {{ t("common.cancel") }}
                </button>
              </div>
            </template>
          </div>

          <div v-if="backupsLoading" class="py-4 text-center text-meta text-muted">
            {{ t("common.loading") }}
          </div>
          <div v-else-if="backupsFailed" class="py-4 text-center text-meta">
            <p class="text-danger">{{ t("common.failed") }}</p>
            <button type="button" class="btn-ghost mt-2" @click="loadBackups">
              {{ t("common.retry") }}
            </button>
          </div>
          <p v-else-if="backups.length === 0" class="py-4 text-center text-meta text-muted">
            {{ t("settings.backupEmpty") }}
          </p>
          <div v-else class="overflow-hidden rounded-xl border border-line/70">
            <div class="hidden grid-cols-[minmax(0,1fr)_6rem_11rem_auto] items-center gap-3 border-b border-line/70 bg-panel2/40 px-3 py-2 text-caption font-semibold uppercase tracking-[0.05em] text-muted sm:grid">
              <span>{{ t("settings.backupHistoryFile") }}</span>
              <span>{{ t("settings.backupHistorySize") }}</span>
              <span>{{ t("settings.backupHistoryTime") }}</span>
              <span class="text-right">{{ t("settings.backupHistoryActions") }}</span>
            </div>
            <div class="max-h-[22rem] divide-y divide-line overflow-y-auto">
              <div v-for="backup in backups" :key="backup.name" class="px-3 py-2.5">
                <div class="grid gap-1.5 sm:grid-cols-[minmax(0,1fr)_6rem_11rem_auto] sm:items-center sm:gap-3">
                  <div class="flex min-w-0 items-center gap-2">
                    <span class="backup-name min-w-0 font-mono text-meta font-medium text-fg2" :title="backup.name">
                      {{ backup.name }}
                    </span>
                    <span
                      v-if="backup.encrypted"
                      class="chip shrink-0 border-accent/40 bg-accent/10 text-accent"
                    >
                      {{ t("settings.backupEncrypted") }}
                    </span>
                  </div>
                  <span class="text-meta text-muted">
                    {{ formatBytes(backupBytes(backup)) }}
                    <span v-if="formatMtime(backup.mtime)" class="sm:hidden">
                      · {{ formatMtime(backup.mtime) }}
                    </span>
                  </span>
                  <span class="hidden text-meta text-muted sm:block">
                    {{ formatMtime(backup.mtime) }}
                  </span>
                  <div class="flex flex-wrap items-center gap-x-2 sm:justify-end">
                    <button
                      type="button"
                      class="min-h-11 px-1 text-meta text-fg2 transition-colors hover:text-accent hover:underline disabled:opacity-50"
                      :disabled="restoreBusy || verifyBusy === backup.name || deletingBackup === backup.name"
                      @click="startVerify(backup)"
                    >
                      {{ verifyBusy === backup.name ? t("common.loading") : t("settings.backupVerify") }}
                    </button>
                    <button
                      type="button"
                      class="min-h-11 px-1 text-meta text-accent transition-colors hover:underline disabled:opacity-50"
                      :disabled="restoreBusy || deletingBackup === backup.name"
                      @click="openRestore(backup)"
                    >
                      {{ t("trash.restore") }}
                    </button>
                    <button
                      type="button"
                      class="min-h-11 px-1 text-meta text-danger transition-colors hover:underline disabled:opacity-50"
                      :disabled="restoreBusy || deletingBackup === backup.name || verifyBusy === backup.name"
                      @click="deleteBackup(backup)"
                    >
                      {{ deletingBackup === backup.name ? t("common.loading") : t("settings.backupDelete") }}
                    </button>
                  </div>
                </div>
                <form
                  v-if="verifyTarget === backup.name"
                  class="mt-2 flex flex-col gap-2 sm:flex-row sm:items-center"
                  @submit.prevent="confirmVerify"
                >
                  <input
                    :id="`settings-backup-verify-${backup.name}`"
                    v-model="verifyPassphrase"
                    type="password"
                    autocomplete="new-password"
                    class="input h-11 min-w-0 flex-1"
                    :placeholder="t('settings.backupPassphrasePlaceholder')"
                    :aria-label="t('settings.backupPassphrase')"
                  />
                  <AppButton
                    type="submit"
                    class="min-h-11"
                    :loading="verifyBusy === backup.name"
                  >
                    {{ t("settings.backupVerify") }}
                  </AppButton>
                  <button
                    type="button"
                    class="min-h-11 px-2 text-meta text-muted transition-colors hover:text-fg"
                    @click="cancelVerify"
                  >
                    {{ t("common.cancel") }}
                  </button>
                </form>
              </div>
            </div>
          </div>
        </div>
      </div>

      <div class="card overflow-hidden p-0">
        <div class="toolbar">
          <div class="flex min-w-0 items-center gap-2">
            <h3 class="toolbar-title">{{ t("settings.backupAutoTitle") }}</h3>
            <span v-if="backupDirty" class="chip border-warning/40 bg-warning/10 text-warning">{{ t("settings.unsaved") }}</span>
          </div>
        </div>
        <div class="space-y-3 p-3">
        <div class="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
          <div>
            <label class="label" for="settings-backup-interval">
              {{ t("settings.backupInterval") }}
            </label>
            <input
              id="settings-backup-interval"
              v-model.number="plain.backup_interval_hours"
              type="number"
              min="0"
              class="input"
            />
          </div>
          <div>
            <label class="label" for="settings-backup-keep">{{ t("settings.backupKeep") }}</label>
            <input
              id="settings-backup-keep"
              v-model.number="plain.backup_keep"
              type="number"
              min="1"
              class="input"
            />
          </div>
          <div>
            <label class="label" for="settings-job-retention">{{ t("settings.jobRetention") }}</label>
            <input
              id="settings-job-retention"
              v-model.number="plain.job_retention_days"
              type="number"
              min="0"
              class="input"
            />
            <p class="mt-1 text-meta text-muted">{{ t("settings.jobRetentionHint") }}</p>
          </div>
          <div>
            <label class="label flex flex-wrap items-baseline justify-between gap-2" for="settings-backup-auto-passphrase">
              <span>{{ t("settings.backupAutoPassphrase") }}</span>
              <span class="font-normal text-muted">{{ t("settings.current") }}: {{ masked.backup_passphrase || t("common.unset") }}</span>
            </label>
            <input
              id="settings-backup-auto-passphrase"
              v-model="backupAutoPassphrase"
              type="password"
              autocomplete="new-password"
              class="input"
              :placeholder="t('settings.backupAutoPassphrasePlaceholder')"
            />
            <p class="mt-1 text-meta text-muted">{{ t("settings.backupAutoPassphraseHint") }}</p>
          </div>
        </div>
        <div class="flex items-center gap-2">
          <AppButton variant="primary" :disabled="savingBackupSettings || !backupDirty" :loading="savingBackupSettings" @click="saveBackupSettings">
            {{ savingBackupSettings ? t("common.saving") : t("settings.save") }}
          </AppButton>
          <button v-if="backupDirty" type="button" class="text-meta text-muted transition-colors hover:text-fg" @click="resetBackup">
            {{ t("settings.discard") }}
          </button>
        </div>
        </div>
      </div>

    </section>

    <section
      v-else-if="active === 'about'"
      role="tabpanel"
      :aria-label="t('settings.tabAbout')"
      class="workspace-form grid gap-4"
    >
      <div class="card space-y-2">
        <h3 class="text-body font-semibold">{{ t("settings.aboutTitle") }}</h3>
        <div v-if="aboutLoading" class="py-4 text-center text-meta text-muted">
          {{ t("common.loading") }}
        </div>
        <div v-else-if="aboutFailed" class="py-4 text-center text-meta">
          <p class="text-danger">{{ t("settings.aboutLoadFailed") }}</p>
          <button type="button" class="btn-ghost mt-2" @click="loadAbout">
            {{ t("common.retry") }}
          </button>
        </div>
        <dl v-else-if="about" class="space-y-1 text-meta">
          <div class="flex items-center justify-between gap-3 border-b border-line/70 py-1.5">
            <dt class="text-muted">{{ t("settings.version") }}</dt>
            <dd class="text-right text-fg2">{{ about.version || t("common.unknown") }}</dd>
          </div>
          <div class="flex items-center justify-between gap-3 border-b border-line/70 py-1.5">
            <dt class="text-muted">{{ t("settings.license") }}</dt>
            <dd class="text-right text-fg2">{{ about.license || t("common.unknown") }}</dd>
          </div>
          <div class="flex items-center justify-between gap-3 border-b border-line/70 py-1.5">
            <dt class="text-muted">{{ t("settings.python") }}</dt>
            <dd class="text-right text-fg2">{{ about.python || t("common.unknown") }}</dd>
          </div>
          <div class="flex items-center justify-between gap-3 border-b border-line/70 py-1.5">
            <dt class="text-muted">{{ t("settings.sqlite") }}</dt>
            <dd class="text-right text-fg2">
              {{ about.sqlite_version || about.sqlite || t("common.unknown") }}
            </dd>
          </div>
          <div class="flex items-center justify-between gap-3 py-1.5">
            <dt class="text-muted">{{ t("settings.dbPath") }}</dt>
            <dd class="max-w-[60%] break-all text-right text-fg2">
              {{ about.db_path || t("common.unknown") }}
            </dd>
          </div>
        </dl>
        <div
          v-if="about"
          class="flex flex-wrap gap-x-4 gap-y-1 border-t border-line/70 pt-2 text-meta"
        >
          <a
            href="/legal/LICENSE"
            target="_blank"
            rel="noopener noreferrer"
            class="text-accent underline decoration-accent/40 underline-offset-2"
          >{{ t("settings.licenseFull") }}</a>
          <a
            href="/legal/THIRD_PARTY_NOTICES.md"
            target="_blank"
            rel="noopener noreferrer"
            class="text-accent underline decoration-accent/40 underline-offset-2"
          >{{ t("settings.thirdPartyNotices") }}</a>
        </div>
      </div>

      <div class="card space-y-2">
        <h3 class="text-body font-semibold">{{ t("settings.docs") }}</h3>
        <div class="flex flex-wrap gap-3 text-meta">
          <a
            v-for="link in docsLinks"
            :key="link.href"
            :href="link.href"
            target="_blank"
            rel="noopener noreferrer"
            class="text-accent underline decoration-accent/40 underline-offset-2"
          >
            {{ t(link.key) }}
          </a>
        </div>
      </div>
    </section>

    <LogViewerDialog v-model:open="logOpen" :source="logSource" :title="logTitle" />
    </div>
    </div>
    </div>
    </div>
  </div>
</template>

<style scoped>
.settings-layout {
  display: grid;
  gap: 1.5rem;
  align-items: start;
}
.settings-nav {
  position: sticky;
  top: 0;
  z-index: 20;
  display: flex;
  flex-direction: row;
  gap: 0.25rem;
  overflow-x: auto;
  overflow-y: hidden;
  padding-bottom: 0.25rem;
  background-color: rgb(var(--color-bg) / 0.92);
  -webkit-backdrop-filter: blur(14px);
  backdrop-filter: blur(14px);
}
.settings-content {
  min-width: 0;
}
.settings-content :deep(.workspace-form) {
  max-width: none;
}
.settings-tab {
  @apply shrink-0 whitespace-nowrap rounded-[10px] px-3 py-2 text-left text-body text-muted transition-colors hover:bg-panel2/60 hover:text-fg;
}
.settings-tab-active {
  @apply bg-accent/10 font-semibold text-fg;
}
@media (min-width: 1024px) {
  .settings-layout {
    grid-template-columns: 13rem minmax(0, 1fr);
    gap: 2rem;
  }
  .settings-nav {
    position: sticky;
    top: 0.25rem;
    flex-direction: column;
    overflow: visible;
    padding-bottom: 0;
    background-color: transparent;
    -webkit-backdrop-filter: none;
    backdrop-filter: none;
  }
  .settings-tab {
    width: 100%;
    padding: 0.6rem 0.85rem;
  }
}

.backup-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

@media (max-width: 639.98px) {
  .backup-name {
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 2;
    white-space: normal;
    overflow-wrap: anywhere;
    line-height: 1.1rem;
  }
}
</style>