<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import {
  api,
  type CollectionLink,
  type Folder,
  type Reminder,
  type ShareLink,
  type Tag,
} from "../lib/api";
import { contentTypeLabel, useI18n } from "../lib/i18n";
import { formatDateTime } from "../lib/datetime";
import MessageDetail from "../components/MessageDetail.vue";
import ShareLinkPanel from "../components/ShareLinkPanel.vue";
import ShareStatusMeta from "../components/ShareStatusMeta.vue";
import CollectionStatusMeta from "../components/CollectionStatusMeta.vue";
import BulkActionBar from "../components/BulkActionBar.vue";
import { useSelectionStore } from "../stores/selection";
import PageHeader from "../components/ui/PageHeader.vue";
import AppButton from "../components/ui/AppButton.vue";
import EmptyState from "../components/ui/EmptyState.vue";
import ErrorState from "../components/ui/ErrorState.vue";
import ListSkeleton from "../components/ui/ListSkeleton.vue";
import { confirmDialog } from "../lib/confirm";
import { copyTextToClipboard } from "../lib/clipboard";
import { collectionStatus, collectionUrl, shareStatus, shareUrl } from "../lib/share";
import { showToast } from "../lib/toast";

interface Msg {
  id: number;
  content_type: string;
  text: string | null;
  caption: string | null;
  date: string;
  sender_name: string | null;
}

interface ShareEntry {
  key: string;
  kind: "share" | "collection";
  token: string;
  status: "active" | "expired" | "paused" | "full";
  passwordProtected: boolean;
  link: ShareLink | CollectionLink;
  title: string;
  scopeLabel: string;
  sourceMeta: string;
  lastActivityAt: string | null;
  createdAt: string | null;
  expiresAt: string | null;
  sourceAvailable: boolean;
  urlPath: string;
  views: number;
  submissions: number;
}

type Tab = "favorites" | "tags" | "folders" | "reminders" | "shares";
type ShareFilter = "all" | "active" | "inactive";
type ShareSort = "newest" | "recent";

const { t } = useI18n();
const router = useRouter();
const selection = useSelectionStore();

const active = ref<Tab>("favorites");
const messageTabs: Tab[] = ["favorites", "tags", "folders"];
const isMessageTab = computed(() => messageTabs.includes(active.value));
const isRemindersTab = computed(() => active.value === "reminders");
const isSharesTab = computed(() => active.value === "shares");
const items = ref<Msg[]>([]);
const loading = ref(false);
const failed = ref(false);
const staleNotice = ref(false);
const detailId = ref<number | null>(null);
const favoritesHasMore = ref(false);
const favoritesOffset = ref(0);
const loadingMoreFavorites = ref(false);
let loadSeq = 0;

interface CachedMessageList {
  items: Msg[];
  offset?: number;
  hasMore?: boolean;
}
const messageCache = new Map<string, CachedMessageList>();

function messageCacheKey(tab: Tab): string | null {
  if (tab === "favorites") return "favorites";
  if (tab === "tags") {
    return selectedTagId.value != null ? `tag:${selectedTagId.value}` : null;
  }
  if (tab === "folders") {
    return selectedFolderId.value != null ? `folder:${selectedFolderId.value}` : null;
  }
  return null;
}

const tagsList = ref<Tag[]>([]);
const tagsLoading = ref(false);
const tagsLoaded = ref(false);
const tagsFailed = ref(false);
const selectedTagId = ref<number | null>(null);

const foldersList = ref<Folder[]>([]);
const foldersLoading = ref(false);
const foldersLoaded = ref(false);
const foldersFailed = ref(false);
const selectedFolderId = ref<number | null>(null);
const folderShareOpen = ref(false);
const folderRename = ref("");
const folderRenameSaving = ref(false);
const folderMoveSaving = ref(false);
const folderMoveSelection = ref("");
const folderDeleteSaving = ref(false);
const folderActionError = ref("");

const sharesList = ref<ShareLink[]>([]);
const collectionsList = ref<CollectionLink[]>([]);
const sharesLoading = ref(false);
const sharesRefreshing = ref(false);
const sharesFailed = ref(false);
const shareFilter = ref<ShareFilter>("all");
const shareSort = ref<ShareSort>("newest");
const revokingShareToken = ref<string | null>(null);
const togglingCollectionKey = ref<string | null>(null);
let sharesLoadSeq = 0;

function entryTime(value: string | null | undefined): number {
  if (!value) return 0;
  const parsed = new Date(value).getTime();
  return Number.isFinite(parsed) ? parsed : 0;
}

function shareEntry(link: ShareLink): ShareEntry {
  return {
    key: `share:${link.token}`,
    kind: "share",
    token: link.token,
    status: shareStatus(link),
    passwordProtected: Boolean(link.password_protected),
    link,
    title: shareTitle(link),
    scopeLabel: shareScope(link),
    sourceMeta: shareSourceMeta(link),
    lastActivityAt: link.last_viewed_at ?? null,
    createdAt: link.created_at ?? null,
    expiresAt: link.expires_at ?? null,
    sourceAvailable: link.source_available !== false,
    urlPath: `/s/${link.token}`,
    views: link.view_count ?? 0,
    submissions: 0,
  };
}

function collectionEntry(link: CollectionLink): ShareEntry {
  return {
    key: `collection:${link.token}`,
    kind: "collection",
    token: link.token,
    status: collectionStatus(link),
    passwordProtected: Boolean(link.password_protected),
    link,
    title: link.title || t("collect.defaultTitle"),
    scopeLabel: t("collect.linkType"),
    sourceMeta: link.thread_title
      ? t("collect.threadSource", { title: link.thread_title })
      : "",
    lastActivityAt: link.last_submitted_at ?? null,
    createdAt: link.created_at ?? null,
    expiresAt: link.expires_at ?? null,
    sourceAvailable: true,
    urlPath: `/c/${link.token}`,
    views: 0,
    submissions: link.submission_count ?? 0,
  };
}

const shareEntries = computed<ShareEntry[]>(() => [
  ...sharesList.value.map(shareEntry),
  ...collectionsList.value.map(collectionEntry),
]);

const shareSummary = computed(() => {
  let active = 0;
  let views = 0;
  let submissions = 0;
  for (const entry of shareEntries.value) {
    if (entry.status === "active") active += 1;
    views += entry.views;
    submissions += entry.submissions;
  }
  return {
    total: shareEntries.value.length,
    active,
    inactive: shareEntries.value.length - active,
    views,
    submissions,
  };
});

const shareFilterOptions = computed(() => [
  { value: "all" as ShareFilter, label: t("share.filterAll"), count: shareSummary.value.total },
  { value: "active" as ShareFilter, label: t("share.statusActive"), count: shareSummary.value.active },
  { value: "inactive" as ShareFilter, label: t("share.statusInactive"), count: shareSummary.value.inactive },
]);

const filteredShares = computed(() => {
  const rows = shareEntries.value.filter((entry) => {
    if (shareFilter.value === "all") return true;
    if (shareFilter.value === "active") return entry.status === "active";
    return entry.status !== "active";
  });
  rows.sort((a, b) => {
    if (shareSort.value === "recent") {
      const diff =
        entryTime(b.lastActivityAt ?? b.createdAt) -
        entryTime(a.lastActivityAt ?? a.createdAt);
      if (diff !== 0) return diff;
    }
    return entryTime(b.createdAt) - entryTime(a.createdAt);
  });
  return rows;
});

function asShareLink(entry: ShareEntry): ShareLink {
  return entry.link as ShareLink;
}

function asCollectionLink(entry: ShareEntry): CollectionLink {
  return entry.link as CollectionLink;
}

const remindersList = ref<Reminder[]>([]);
const remindersLoading = ref(false);
const remindersFailed = ref(false);
const deletingReminderId = ref<number | null>(null);

const simpleBulk = ref(false);
const selectedReminders = ref<number[]>([]);
const selectedShares = ref<string[]>([]);
const simpleBulkBusy = ref(false);
const simpleBulkError = ref("");
const simpleBulkActive = computed(
  () => simpleBulk.value && (isRemindersTab.value || isSharesTab.value),
);
const simpleBulkCount = computed(() => {
  if (isRemindersTab.value) return selectedReminders.value.length;
  if (isSharesTab.value) return selectedShares.value.length;
  return 0;
});
const bulkButtonActive = computed(() =>
  isMessageTab.value ? selection.active : simpleBulkActive.value,
);
const canBulk = computed(
  () => isMessageTab.value || isRemindersTab.value || isSharesTab.value,
);

const tabs: { key: Tab; label: string }[] = [
  { key: "favorites", label: "library.tabFavorites" },
  { key: "tags", label: "library.tabTags" },
  { key: "folders", label: "library.tabFolders" },
  { key: "reminders", label: "library.tabReminders" },
  { key: "shares", label: "library.tabShares" },
];

function onTabKeydown(event: KeyboardEvent, index: number) {
  if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
  event.preventDefault();
  let next = index;
  if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
  if (event.key === "ArrowLeft") next = (index - 1 + tabs.length) % tabs.length;
  if (event.key === "Home") next = 0;
  if (event.key === "End") next = tabs.length - 1;
  active.value = tabs[next].key;
  void nextTick(() => {
    const parent = (event.currentTarget as HTMLElement | null)?.parentElement;
    parent?.querySelectorAll<HTMLElement>('[role="tab"]')[next]?.focus();
  });
}

const libraryScope = computed(() => {
  if (active.value === "favorites") {
    return { key: "library:favorites", label: t("library.tabFavorites") };
  }
  if (active.value === "tags") {
    const tag = tagsList.value.find((item) => item.id === selectedTagId.value);
    return {
      key: `library:tags:${selectedTagId.value ?? "none"}`,
      label: tag ? `${t("library.tabTags")} · ${tag.name}` : t("library.tabTags"),
    };
  }
  if (active.value === "folders") {
    const folder = foldersList.value.find((item) => item.id === selectedFolderId.value);
    return {
      key: `library:folders:${selectedFolderId.value ?? "none"}`,
      label: folder
        ? `${t("library.tabFolders")} · ${folder.name}`
        : t("library.tabFolders"),
    };
  }
  if (active.value === "reminders") {
    return { key: "library:reminders", label: t("library.tabReminders") };
  }
  return { key: "library:shares", label: t("library.tabShares") };
});
watch(libraryScope, (scope) => selection.useScope(scope.key, scope.label), { immediate: true });

const showLoading = computed(
  () =>
    loading.value ||
    (active.value === "tags" && tagsLoading.value) ||
    (active.value === "folders" && foldersLoading.value) ||
    (active.value === "reminders" && remindersLoading.value) ||
    (active.value === "shares" && sharesLoading.value),
);

const showSkeleton = ref(false);
let skeletonTimer: ReturnType<typeof setTimeout> | null = null;
watch(
  showLoading,
  (value) => {
    if (skeletonTimer) {
      clearTimeout(skeletonTimer);
      skeletonTimer = null;
    }
    if (!value) {
      showSkeleton.value = false;
      return;
    }
    skeletonTimer = setTimeout(() => {
      skeletonTimer = null;
      showSkeleton.value = true;
    }, 180);
  },
  { immediate: true },
);
onUnmounted(() => {
  if (skeletonTimer) clearTimeout(skeletonTimer);
  window.removeEventListener("focus", onLibraryWindowFocus);
  document.removeEventListener("visibilitychange", onLibraryVisibilityChange);
});

const emptyIcon = computed(() => {
  if (active.value === "favorites") return "star";
  if (active.value === "tags") return "tag";
  if (active.value === "folders") return "folder";
  if (active.value === "reminders") return "bell";
  return "share";
});

const emptyMessage = computed(() => {
  if (active.value === "favorites") return t("library.emptyFavorites");
  if (active.value === "tags") {
    if (!tagsList.value.length) return t("library.emptyTags");
    if (selectedTagId.value == null) return t("library.selectTag");
    return t("library.emptyTagMessages");
  }
  if (active.value === "reminders") return t("library.emptyReminders");
  if (active.value === "shares") return t("library.emptyShares");
  if (!foldersList.value.length) return t("library.emptyFolders");
  if (selectedFolderId.value == null) return t("library.selectFolder");
  return t("library.emptyFolderMessages");
});

const showMessages = computed(() => {
  if (active.value === "tags") {
    return tagsList.value.length > 0 && selectedTagId.value != null;
  }
  if (active.value === "folders") {
    return foldersList.value.length > 0 && selectedFolderId.value != null;
  }
  return true;
});

const selectedFolder = computed(
  () => foldersList.value.find((folder) => folder.id === selectedFolderId.value) ?? null,
);

const folderMoveOptions = computed(() => {
  const selected = selectedFolderId.value;
  if (selected == null) return [];
  const blocked = new Set<number>([selected]);
  let changed = true;
  while (changed) {
    changed = false;
    for (const folder of foldersList.value) {
      if (
        folder.parent_id != null &&
        blocked.has(folder.parent_id) &&
        !blocked.has(folder.id)
      ) {
        blocked.add(folder.id);
        changed = true;
      }
    }
  }
  return foldersList.value.filter((folder) => !blocked.has(folder.id));
});

async function loadTagsList(force = false) {
  if (tagsLoaded.value && !force) return;
  const silent = tagsLoaded.value;
  if (!silent) {
    tagsLoading.value = true;
    tagsFailed.value = false;
  }
  try {
    const data = await api.listTags();
    tagsList.value = data.items || [];
    tagsLoaded.value = true;
    if (silent) staleNotice.value = false;
  } catch {
    if (silent) {
      staleNotice.value = true;
    } else {
      tagsFailed.value = true;
    }
  } finally {
    if (!silent) tagsLoading.value = false;
  }
}

async function loadFoldersList(force = false) {
  if (foldersLoaded.value && !force) return;
  const silent = foldersLoaded.value;
  if (!silent) {
    foldersLoading.value = true;
    foldersFailed.value = false;
  }
  try {
    const data = await api.listFolders();
    foldersList.value = data.items || [];
    foldersLoaded.value = true;
    if (silent) staleNotice.value = false;
  } catch {
    if (silent) {
      staleNotice.value = true;
    } else {
      foldersFailed.value = true;
    }
  } finally {
    if (!silent) foldersLoading.value = false;
  }
}

async function loadRemindersList(silent = false) {
  if (silent && remindersLoading.value) return;
  if (!silent) {
    remindersLoading.value = true;
    remindersFailed.value = false;
  }
  try {
    const data = await api.listReminders("pending", 100);
    remindersList.value = data.items || [];
    staleNotice.value = false;
  } catch {
    if (silent) {
      staleNotice.value = true;
    } else {
      remindersFailed.value = true;
      remindersList.value = [];
    }
  } finally {
    if (!silent) remindersLoading.value = false;
  }
}

async function loadShares(silent = false) {
  if (silent && (sharesLoading.value || sharesRefreshing.value)) return;
  const seq = ++sharesLoadSeq;
  if (silent) {
    sharesRefreshing.value = true;
  } else {
    sharesLoading.value = true;
    sharesFailed.value = false;
  }
  try {
    const [shareData, collectionData] = await Promise.all([
      api.listShares(),
      api.listCollections(),
    ]);
    if (seq !== sharesLoadSeq) return;
    sharesList.value = shareData.items || [];
    collectionsList.value = collectionData.items || [];
    staleNotice.value = false;
  } catch {
    if (seq !== sharesLoadSeq) return;
    if (silent) {
      staleNotice.value = true;
    } else {
      sharesFailed.value = true;
      sharesList.value = [];
      collectionsList.value = [];
    }
  } finally {
    if (silent) sharesRefreshing.value = false;
    if (seq === sharesLoadSeq) sharesLoading.value = false;
  }
}

function refreshActiveInBackground() {
  if (document.hidden || simpleBulkActive.value) return;
  if (active.value === "shares") {
    void loadShares(true);
    return;
  }
  if (active.value === "reminders") {
    void loadRemindersList(true);
    return;
  }
  if (active.value === "tags") void loadTagsList(true);
  if (active.value === "folders") void loadFoldersList(true);
  if (isMessageTab.value) void loadCurrent();
}

function onLibraryWindowFocus() {
  refreshActiveInBackground();
}

function onLibraryVisibilityChange() {
  if (!document.hidden) refreshActiveInBackground();
}

async function revokeEntry(entry: ShareEntry) {
  if (revokingShareToken.value != null) return;
  const ok = await confirmDialog({
    message:
      entry.kind === "collection"
        ? t("collect.revokeConfirm")
        : t("library.shareRevokeConfirm"),
    danger: true,
  });
  if (!ok) return;
  revokingShareToken.value = entry.key;
  try {
    if (entry.kind === "collection") {
      await api.deleteCollection(entry.token);
      collectionsList.value = collectionsList.value.filter(
        (item) => item.token !== entry.token,
      );
    } else {
      await api.revokeShare(entry.token);
      sharesList.value = sharesList.value.filter((item) => item.token !== entry.token);
    }
  } catch {
    showToast(
      entry.kind === "collection"
        ? t("collect.revokeFailed")
        : t("library.shareRevokeFailed"),
      "error",
    );
  } finally {
    revokingShareToken.value = null;
  }
}

async function copyEntry(entry: ShareEntry) {
  const url = entry.kind === "collection" ? collectionUrl(entry.token) : shareUrl(entry.token);
  const ok = await copyTextToClipboard(url);
  showToast(ok ? t("share.copied") : t("share.copyFailed"), ok ? "success" : "error");
}

async function toggleCollection(entry: ShareEntry) {
  if (
    entry.kind !== "collection" ||
    togglingCollectionKey.value != null ||
    revokingShareToken.value != null
  ) {
    return;
  }
  const link = entry.link as CollectionLink;
  const nextEnabled = link.enabled === false;
  togglingCollectionKey.value = entry.key;
  try {
    const updated = await api.updateCollection(entry.token, nextEnabled);
    collectionsList.value = collectionsList.value.map((item) =>
      item.token === updated.token ? updated : item,
    );
    showToast(t(nextEnabled ? "collect.resumed" : "collect.paused"));
  } catch {
    showToast(
      t(nextEnabled ? "collect.resumeFailed" : "collect.pauseFailed"),
      "error",
    );
  } finally {
    togglingCollectionKey.value = null;
  }
}

function openShareSource(entry: ShareEntry) {
  if (!entry.sourceAvailable) return;
  if (entry.kind === "collection") {
    const link = entry.link as CollectionLink;
    void router.push({
      path: "/local",
      query: { thread: String(link.thread_id) },
    });
    return;
  }
  const link = entry.link as ShareLink;
  if (link.scope_type === "message") {
    openDetail(link.scope_id);
    return;
  }
  if (link.scope_type === "folder") {
    cancelSimpleBulk();
    selectedFolderId.value = link.scope_id;
    active.value = "folders";
    return;
  }
  const threadId = link.preview?.thread_id;
  if (link.scope_type === "local_message" && threadId != null) {
    void router.push({
      path: "/local",
      query: { thread: String(threadId), message: String(link.scope_id) },
    });
  }
}

function shareScope(link: ShareLink): string {
  if (link.scope_type === "folder") {
    return t("library.shareScopeFolder", { id: link.scope_id });
  }
  if (link.scope_type === "local_message") {
    return t("library.shareScopeLocalMessage", { id: link.scope_id });
  }
  return t("library.shareScopeMessage", { id: link.scope_id });
}

function shareTitle(link: ShareLink): string {
  if (link.source_available === false) return t("share.sourceUnavailable");
  const preview = link.preview;
  if (link.scope_type === "folder") {
    return preview?.name || t("library.shareScopeFolder", { id: link.scope_id });
  }
  if (link.scope_type === "local_message") {
    if (preview?.text) return preview.text;
    const count = preview?.attachment_count ?? 0;
    if (count > 0) return t("share.attachmentCount", { count });
    return t("local.attachment");
  }
  if (preview?.text) return preview.text;
  if (preview?.content_type) {
    return `[${contentTypeLabel(preview.content_type)}]`;
  }
  return t("library.shareScopeMessage", { id: link.scope_id });
}

function shareSourceMeta(link: ShareLink): string {
  if (link.source_available === false) return "";
  const preview = link.preview;
  if (!preview) return "";
  if (link.scope_type === "folder") {
    return t("share.messageCount", { count: preview.message_count ?? 0 });
  }
  const parts: string[] = [];
  if (link.scope_type === "local_message") {
    if (preview.author) parts.push(preview.author);
    const attachmentCount = preview.attachment_count ?? 0;
    if (attachmentCount > 0) {
      parts.push(t("share.attachmentCount", { count: attachmentCount }));
    }
  } else {
    parts.push(preview.sender_name || t("chat.unknownSource"));
  }
  if (preview.date) parts.push(formatDateTime(preview.date));
  return parts.join(" · ");
}

function shareExpiry(expiresAt: string | null | undefined): string {
  if (!expiresAt) return t("share.never");
  return t("share.expiresAt", { time: formatDateTime(expiresAt) });
}

async function removeReminder(id: number) {
  if (deletingReminderId.value != null) return;
  deletingReminderId.value = id;
  try {
    await api.deleteReminder(id);
    await loadRemindersList();
  } catch (e: any) {
    showToast(e?.message || t("library.reminderDeleteFailed"), "error");
  } finally {
    deletingReminderId.value = null;
  }
}

function toggleBulk() {
  if (isMessageTab.value) {
    if (selection.active) selection.stop();
    else selection.start();
    return;
  }
  if (simpleBulkActive.value) cancelSimpleBulk();
  else startSimpleBulk();
}

function startSimpleBulk() {
  simpleBulk.value = true;
  selectedReminders.value = [];
  selectedShares.value = [];
  simpleBulkError.value = "";
}

function cancelSimpleBulk() {
  simpleBulk.value = false;
  selectedReminders.value = [];
  selectedShares.value = [];
  simpleBulkError.value = "";
}

function toggleReminderSelection(id: number) {
  selectedReminders.value = selectedReminders.value.includes(id)
    ? selectedReminders.value.filter((value) => value !== id)
    : [...selectedReminders.value, id];
}

function toggleShareSelection(token: string) {
  selectedShares.value = selectedShares.value.includes(token)
    ? selectedShares.value.filter((value) => value !== token)
    : [...selectedShares.value, token];
}

function selectAllSimpleBulk() {
  if (isRemindersTab.value) {
    selectedReminders.value = remindersList.value.map((item) => item.id);
  } else if (isSharesTab.value) {
    const keys = filteredShares.value.map((item) => item.key);
    if (keys.length > 200) {
      showToast(t("library.bulkShareLimit", { max: 200 }), "error");
    }
    selectedShares.value = keys.slice(0, 200);
  }
}

async function runSimpleBulkAction() {
  if (!simpleBulkActive.value || simpleBulkCount.value === 0 || simpleBulkBusy.value) return;
  const reminders = isRemindersTab.value;
  const count = simpleBulkCount.value;
  const ok = await confirmDialog({
    message: reminders
      ? t("library.bulkDeleteRemindersConfirm", { count })
      : t("library.bulkRevokeSharesConfirm", { count }),
    danger: true,
    confirmLabel: reminders ? t("common.delete") : t("library.shareRevoke"),
  });
  if (!ok) return;
  simpleBulkBusy.value = true;
  simpleBulkError.value = "";
  try {
    if (reminders) {
      const res = await api.bulkDeleteReminders([...selectedReminders.value]);
      showToast(t("library.bulkDeleteRemindersDone", { count: res.deleted }));
      cancelSimpleBulk();
      await loadRemindersList();
    } else {
      const keys = [...selectedShares.value];
      const shareTokens = keys
        .filter((key) => key.startsWith("share:"))
        .map((key) => key.slice("share:".length));
      const collectionTokens = keys
        .filter((key) => key.startsWith("collection:"))
        .map((key) => key.slice("collection:".length));
      const tasks: Promise<number>[] = [];
      if (shareTokens.length) {
        tasks.push(api.bulkRevokeShares(shareTokens).then((res) => res.revoked));
      }
      if (collectionTokens.length) {
        tasks.push(
          api.bulkDeleteCollections(collectionTokens).then((res) => res.deleted),
        );
      }
      const results = await Promise.allSettled(tasks);
      let revoked = 0;
      let failed = 0;
      for (const result of results) {
        if (result.status === "fulfilled") revoked += result.value;
        else failed += 1;
      }
      cancelSimpleBulk();
      await loadShares();
      if (failed) {
        showToast(
          t("library.bulkRevokePartial", { done: revoked, failed }),
          "error",
        );
      } else {
        showToast(t("library.bulkRevokeSharesDone", { count: revoked }));
      }
    }
  } catch (e: any) {
    simpleBulkError.value = e?.message || t("common.failed");
    showToast(simpleBulkError.value, "error");
  } finally {
    simpleBulkBusy.value = false;
  }
}

function reminderSummary(reminder: Reminder): string {
  const message = reminder.message;
  if (!message) return t("common.unknown");
  return message.text || message.caption || `#${message.id}`;
}

function useCachedMessages(cached: CachedMessageList | undefined) {
  if (cached) {
    items.value = cached.items;
    loading.value = false;
  } else {
    items.value = [];
    loading.value = true;
  }
}

async function loadCurrent() {
  const seq = ++loadSeq;
  const tab = active.value;
  failed.value = false;
  staleNotice.value = false;
  if (tab === "shares") return;
  if (tab === "reminders") {
    await loadRemindersList();
    return;
  }
  if (tab === "favorites") {
    const key = "favorites";
    const cached = messageCache.get(key);
    useCachedMessages(cached);
    if (cached) {
      favoritesOffset.value = cached.offset ?? cached.items.length;
      favoritesHasMore.value = Boolean(cached.hasMore);
    } else {
      favoritesOffset.value = 0;
      favoritesHasMore.value = false;
    }
    try {
      const data = await api.listFavorites(200, 0);
      if (seq !== loadSeq || active.value !== "favorites") return;
      const nextItems = data.items || [];
      items.value = nextItems;
      favoritesOffset.value = nextItems.length;
      favoritesHasMore.value = Boolean(data.has_more);
      messageCache.set(key, {
        items: nextItems,
        offset: nextItems.length,
        hasMore: Boolean(data.has_more),
      });
      staleNotice.value = false;
    } catch {
      if (seq === loadSeq && active.value === "favorites") {
        if (cached) {
          staleNotice.value = true;
        } else {
          failed.value = true;
          items.value = [];
        }
      }
    } finally {
      if (seq === loadSeq) loading.value = false;
    }
    return;
  }

  if (tab === "tags") {
    const tagId = selectedTagId.value;
    if (tagId == null) {
      items.value = [];
      loading.value = false;
      return;
    }
    const key = `tag:${tagId}`;
    const cached = messageCache.get(key);
    useCachedMessages(cached);
    try {
      const data = await api.listTagMessages(tagId, 50);
      if (seq !== loadSeq || active.value !== "tags" || selectedTagId.value !== tagId) return;
      const nextItems = data.items || [];
      items.value = nextItems;
      messageCache.set(key, { items: nextItems });
      staleNotice.value = false;
    } catch {
      if (seq === loadSeq && active.value === "tags" && selectedTagId.value === tagId) {
        if (cached) {
          staleNotice.value = true;
        } else {
          failed.value = true;
          items.value = [];
        }
      }
    } finally {
      if (seq === loadSeq) loading.value = false;
    }
    return;
  }

  const folderId = selectedFolderId.value;
  if (folderId == null) {
    items.value = [];
    loading.value = false;
    return;
  }
  const key = `folder:${folderId}`;
  const cached = messageCache.get(key);
  useCachedMessages(cached);
  try {
    const data = await api.listFolderMessages(folderId, 50);
    if (seq !== loadSeq || active.value !== "folders" || selectedFolderId.value !== folderId) return;
    const nextItems = data.items || [];
    items.value = nextItems;
    messageCache.set(key, { items: nextItems });
    staleNotice.value = false;
  } catch {
    if (seq === loadSeq && active.value === "folders" && selectedFolderId.value === folderId) {
      if (cached) {
        staleNotice.value = true;
      } else {
        failed.value = true;
        items.value = [];
      }
    }
  } finally {
    if (seq === loadSeq) loading.value = false;
  }
}

async function loadMoreFavorites() {
  if (loadingMoreFavorites.value || !favoritesHasMore.value || active.value !== "favorites") return;
  const seq = loadSeq;
  loadingMoreFavorites.value = true;
  try {
    const data = await api.listFavorites(200, favoritesOffset.value);
    if (seq !== loadSeq || active.value !== "favorites") return;
    const seen = new Set(items.value.map((item) => item.id));
    const nextItems = [
      ...items.value,
      ...(data.items || []).filter((item) => !seen.has(item.id)),
    ];
    items.value = nextItems;
    favoritesOffset.value += (data.items || []).length;
    favoritesHasMore.value = Boolean(data.has_more);
    messageCache.set("favorites", {
      items: nextItems,
      offset: favoritesOffset.value,
      hasMore: favoritesHasMore.value,
    });
  } catch (e: any) {
    showToast(e?.message || t("chat.loadMoreFailed"), "error");
  } finally {
    loadingMoreFavorites.value = false;
  }
}

function selectTag(id: number) {
  selectedTagId.value = id;
  void loadCurrent();
}

function selectFolder() {
  void loadCurrent();
}

function selectAllVisible() {
  if (!isMessageTab.value) return;
  selection.set(items.value.map((item) => item.id));
}

async function renameFolder() {
  if (selectedFolderId.value == null || folderRenameSaving.value) return;
  const name = folderRename.value.trim();
  if (!name) {
    folderActionError.value = t("library.folderUpdateFailed");
    return;
  }
  folderRenameSaving.value = true;
  folderActionError.value = "";
  try {
    const folder = await api.updateFolder(selectedFolderId.value, { name });
    folderRename.value = folder.name;
    await loadFoldersList(true);
    await loadCurrent();
  } catch {
    folderActionError.value = t("library.folderUpdateFailed");
  } finally {
    folderRenameSaving.value = false;
  }
}

async function deleteFolder() {
  const folder = selectedFolder.value;
  if (!folder || folderDeleteSaving.value) return;
  const ok = await confirmDialog({
    message: t("library.folderDeleteConfirm", { name: folder.name }),
    danger: true,
  });
  if (!ok) return;
  folderDeleteSaving.value = true;
  folderActionError.value = "";
  try {
    await api.deleteFolder(folder.id);
    messageCache.delete(`folder:${folder.id}`);
    selectedFolderId.value = null;
    folderShareOpen.value = false;
    items.value = [];
    await loadFoldersList(true);
    await loadCurrent();
  } catch {
    folderActionError.value = t("library.folderDeleteFailed");
  } finally {
    folderDeleteSaving.value = false;
  }
}

async function moveFolder() {
  if (
    selectedFolderId.value == null ||
    folderMoveSaving.value ||
    !folderMoveSelection.value
  ) {
    return;
  }
  const parentId =
    folderMoveSelection.value === "root"
      ? null
      : Number(folderMoveSelection.value);
  if (parentId !== null && !Number.isFinite(parentId)) {
    folderActionError.value = t("library.folderUpdateFailed");
    return;
  }
  folderMoveSaving.value = true;
  folderActionError.value = "";
  try {
    await api.updateFolder(selectedFolderId.value, { parent_id: parentId });
    folderMoveSelection.value = "";
    await loadFoldersList(true);
    await loadCurrent();
  } catch {
    folderActionError.value = t("library.folderUpdateFailed");
  } finally {
    folderMoveSaving.value = false;
  }
}

function openDetail(id: number) {
  detailId.value = id;
}

function onDetailClose() {
  detailId.value = null;
  if (isSharesTab.value) void loadShares();
}

function onDetailChanged() {
  if (active.value === "tags") void loadTagsList(true);
  if (active.value === "folders") void loadFoldersList(true);
  void loadCurrent();
}

function onDetailDeleted() {
  detailId.value = null;
  onDetailChanged();
}

function summary(m: Msg): string {
  return m.text || m.caption || `[${contentTypeLabel(m.content_type)}]`;
}

watch(active, (tab) => {
  cancelSimpleBulk();
  if (!messageTabs.includes(tab)) selection.stop();
  if (tab === "shares") {
    void loadShares();
    return;
  }
  if (tab === "tags") {
    if (!tagsLoaded.value) {
      void loadTagsList().then(() => {
        if (active.value === "tags") void loadCurrent();
      });
      return;
    }
    void loadTagsList(true);
  }
  if (tab === "folders") {
    if (!foldersLoaded.value) {
      void loadFoldersList().then(() => {
        if (active.value === "folders") void loadCurrent();
      });
      return;
    }
    void loadFoldersList(true);
  }
  void loadCurrent();
});

watch(selectedFolderId, () => {
  folderShareOpen.value = false;
  folderRename.value = selectedFolder.value?.name ?? "";
  folderMoveSelection.value = "";
  folderActionError.value = "";
});

watch(filteredShares, () => {
  if (selectedShares.value.length === 0) return;
  const visible = new Set(filteredShares.value.map((item) => item.key));
  selectedShares.value = selectedShares.value.filter((key) => visible.has(key));
});

onMounted(() => {
  void loadCurrent();
  window.addEventListener("focus", onLibraryWindowFocus);
  document.addEventListener("visibilitychange", onLibraryVisibilityChange);
});
</script>

<template>
  <div class="flex h-full flex-col">
    <PageHeader :title="t('library.title')">
      <template #actions>
        <div class="flex min-h-[30px] items-center">
          <AppButton
            v-if="canBulk"
            size="sm"
            :variant="bulkButtonActive ? 'primary' : 'ghost'"
            @click="toggleBulk"
          >
            {{ bulkButtonActive ? t("chat.bulkCancel") : t("chat.bulk") }}
          </AppButton>
        </div>
      </template>
    </PageHeader>

    <BulkActionBar
      v-if="isMessageTab"
      :select-all-available="true"
      @changed="loadCurrent"
      @deleted="loadCurrent"
      @select-all="selectAllVisible"
    />

    <div class="toolbar flex-nowrap gap-1 overflow-x-auto">
      <div
        class="workspace-form flex snap-x gap-1"
        role="tablist"
        :aria-label="t('library.tabs')"
      >
      <button
        v-for="(tab, index) in tabs"
        :key="tab.key"
        type="button"
        role="tab"
        class="shrink-0 snap-start rounded-full px-3.5 py-1.5 text-body transition-colors"
        :class="
          active === tab.key
            ? 'bg-accent/10 font-medium text-accent'
            : 'text-muted hover:bg-panel2/70 hover:text-fg'
        "
        :aria-selected="active === tab.key"
        :tabindex="active === tab.key ? 0 : -1"
        @click="active = tab.key"
        @keydown="onTabKeydown($event, index)"
      >
        {{ t(tab.label) }}
      </button>
      </div>
    </div>

    <div class="workspace-form flex-1 overflow-y-auto px-4 py-5 sm:px-6 sm:py-6">
      <p
        v-if="staleNotice"
        class="mb-3 rounded-lg border border-warning/30 bg-warning/10 px-3 py-2 text-meta text-warning"
        role="status"
      >
        {{ t("library.staleNotice") }}
      </p>
      <div
        v-if="active === 'tags' && (tagsLoading || tagsFailed || tagsList.length)"
        class="mb-3"
      >
        <div v-if="tagsLoading" class="flex flex-wrap gap-1.5" aria-hidden="true">
          <span
            v-for="index in 4"
            :key="index"
            class="chip h-7 w-16 animate-pulse border-line/50 bg-panel2/70"
          ></span>
        </div>
        <div
          v-else-if="tagsFailed"
          class="flex flex-wrap items-center gap-2 text-meta text-danger"
          role="alert"
        >
          <span>{{ t("library.loadFailed") }}</span>
          <AppButton size="sm" @click="loadTagsList">{{ t("common.retry") }}</AppButton>
        </div>
        <div v-else class="flex flex-wrap items-center gap-1.5">
          <button
            v-for="tag in tagsList"
            :key="tag.id"
            type="button"
            class="chip"
            :class="selectedTagId === tag.id ? 'chip-active' : ''"
            :aria-pressed="selectedTagId === tag.id"
            @click="selectTag(tag.id)"
          >
            <span
              v-if="tag.color"
              class="inline-block h-2 w-2 rounded-full"
              :style="{ backgroundColor: tag.color }"
            ></span>
            {{ tag.name }}
          </button>
        </div>
      </div>

      <div
        v-if="active === 'folders' && (foldersLoading || foldersFailed || foldersList.length)"
        class="mb-3 space-y-2"
      >
        <div
          v-if="foldersLoading"
          class="h-9 max-w-sm animate-pulse rounded-lg border border-line/50 bg-panel2/70"
          aria-hidden="true"
        ></div>
        <div
          v-else-if="foldersFailed"
          class="flex flex-wrap items-center gap-2 text-meta text-danger"
          role="alert"
        >
          <span>{{ t("library.loadFailed") }}</span>
          <AppButton size="sm" @click="loadFoldersList">{{ t("common.retry") }}</AppButton>
        </div>
        <template v-else>
          <select
            v-model.number="selectedFolderId"
            class="input max-w-sm"
            :aria-label="t('library.selectFolder')"
            @change="selectFolder"
          >
            <option :value="null" disabled>{{ t("library.selectFolder") }}</option>
            <option v-for="folder in foldersList" :key="folder.id" :value="folder.id">
              {{ folder.name }} · {{ t("library.messageCount", { count: folder.message_count }) }}
            </option>
          </select>

          <div v-if="selectedFolder" class="space-y-2 rounded-lg border border-line bg-panel p-2.5">
            <div class="flex flex-col gap-1.5 sm:flex-row sm:items-center">
              <label class="text-meta text-muted sm:w-28" for="folder-rename">
                {{ t("library.folderRename") }}
              </label>
              <input
                id="folder-rename"
                v-model="folderRename"
                type="text"
                class="input flex-1"
                :placeholder="t('library.folderRenamePlaceholder')"
                @keydown.enter="renameFolder"
              />
              <AppButton
                size="sm"
                :disabled="folderRenameSaving"
                :loading="folderRenameSaving"
                @click="renameFolder"
              >
                {{ folderRenameSaving ? t("common.saving") : t("common.save") }}
              </AppButton>
            </div>
            <div class="flex flex-col gap-1.5 sm:flex-row sm:items-center">
              <label class="text-meta text-muted sm:w-28" for="folder-move">
                {{ t("library.folderMove") }}
              </label>
              <select
                id="folder-move"
                v-model="folderMoveSelection"
                class="input flex-1"
              >
                <option value="">{{ t("library.folderMovePlaceholder") }}</option>
                <option value="root">{{ t("library.folderMoveRoot") }}</option>
                <option
                  v-for="folder in folderMoveOptions"
                  :key="folder.id"
                  :value="String(folder.id)"
                >
                  {{ folder.name }}
                </option>
              </select>
              <AppButton
                size="sm"
                :disabled="folderMoveSaving || !folderMoveSelection"
                :loading="folderMoveSaving"
                @click="moveFolder"
              >
                {{ folderMoveSaving ? t("common.saving") : t("library.folderMoveAction") }}
              </AppButton>
            </div>
            <div class="flex justify-end">
              <AppButton
                variant="danger"
                size="sm"
                :loading="folderDeleteSaving"
                :disabled="folderDeleteSaving"
                @click="deleteFolder"
              >
                {{ folderDeleteSaving ? t("common.saving") : t("library.folderDelete") }}
              </AppButton>
            </div>
            <p v-if="folderActionError" class="text-meta text-danger">{{ folderActionError }}</p>
          </div>

          <div v-if="selectedFolderId != null">
            <AppButton
              size="sm"
              :aria-expanded="folderShareOpen"
              @click="folderShareOpen = !folderShareOpen"
            >
              {{ folderShareOpen ? t("share.hideFolderShare") : t("share.shareFolder") }}
            </AppButton>
            <div v-if="folderShareOpen" class="mt-2">
              <ShareLinkPanel scope-type="folder" :scope-id="selectedFolderId" />
            </div>
          </div>
        </template>
      </div>

      <template v-if="active === 'reminders'">
        <ListSkeleton
          v-if="showSkeleton && remindersLoading"
          variant="rows"
          :count="3"
          :label="t('common.loading')"
        />
        <div v-else-if="remindersLoading" class="min-h-[8rem]" aria-hidden="true"></div>
        <ErrorState
          v-else-if="remindersFailed"
          :title="t('library.loadFailed')"
          :retry-label="t('common.retry')"
          @retry="loadCurrent"
        />
        <EmptyState
          v-else-if="remindersList.length === 0"
          icon="bell"
          :title="t('library.emptyReminders')"
        />
        <div v-else class="overflow-hidden rounded-2xl border border-line/60 bg-panel/80 shadow-depth-card">
          <div
            v-for="reminder in remindersList"
            :key="reminder.id"
            class="list-row items-start gap-3"
            :class="{ 'is-selected': simpleBulkActive && selectedReminders.includes(reminder.id) }"
          >
            <label v-if="simpleBulkActive" class="flex shrink-0 items-center" @click.stop>
              <input
                type="checkbox"
                class="h-4 w-4 accent-accent"
                :checked="selectedReminders.includes(reminder.id)"
                :aria-label="t('library.selectReminder')"
                @change="toggleReminderSelection(reminder.id)"
              />
            </label>
            <button
              type="button"
              class="min-w-0 flex-1 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
              @click="openDetail(reminder.message_id)"
            >
              <p class="line-clamp-1 whitespace-pre-wrap break-words text-body text-fg">
                {{ reminderSummary(reminder) }}
              </p>
              <div class="mt-0.5 flex flex-wrap items-center gap-x-2 text-meta text-muted">
                <time>{{ formatDateTime(reminder.remind_at) }}</time>
                <span>· #{{ reminder.message_id }}</span>
              </div>
            </button>
            <AppButton
              v-if="!simpleBulkActive"
              size="sm"
              variant="danger"
              class="shrink-0"
              :loading="deletingReminderId === reminder.id"
              :disabled="deletingReminderId === reminder.id"
              @click="removeReminder(reminder.id)"
            >
              {{ t("common.delete") }}
            </AppButton>
          </div>
        </div>
      </template>

      <template v-else-if="active === 'shares'">
        <ListSkeleton
          v-if="showSkeleton && sharesLoading"
          variant="rows"
          :count="3"
          :label="t('common.loading')"
        />
        <div v-else-if="sharesLoading" class="min-h-[8rem]" aria-hidden="true"></div>
        <ErrorState
          v-else-if="sharesFailed"
          :title="t('library.loadFailed')"
          :retry-label="t('common.retry')"
          @retry="loadShares()"
        />
        <EmptyState
          v-else-if="shareEntries.length === 0"
          icon="share"
          :title="t('library.emptyShares')"
        />
        <template v-else>
          <div class="mb-3 flex flex-wrap items-center gap-2">
            <div
              class="flex flex-wrap items-center gap-1.5"
              role="group"
              :aria-label="t('share.filterStatus')"
            >
              <button
                v-for="option in shareFilterOptions"
                :key="option.value"
                type="button"
                class="chip"
                :class="shareFilter === option.value ? 'chip-active' : ''"
                :aria-pressed="shareFilter === option.value"
                @click="shareFilter = option.value"
              >
                {{ option.label }}
                <span class="tabular-nums">{{ option.count }}</span>
              </button>
            </div>
            <span class="text-meta tabular-nums text-muted">
              {{
                t("share.summary", {
                  total: shareSummary.total,
                  active: shareSummary.active,
                  views: shareSummary.views,
                  count: shareSummary.views,
                })
              }}
            </span>
            <span
              v-if="shareSummary.submissions"
              class="text-meta tabular-nums text-muted"
            >
              {{ t("collect.submissions", { count: shareSummary.submissions }) }}
            </span>
            <div class="ml-auto flex items-center gap-1.5">
              <label for="library-share-sort" class="text-meta text-muted">
                {{ t("share.sort") }}
              </label>
              <select
                id="library-share-sort"
                v-model="shareSort"
                class="input !min-h-9 !w-auto min-w-[8.5rem] !rounded-full !bg-panel2/50 !py-1 text-meta"
              >
                <option value="newest">{{ t("share.sortNewest") }}</option>
                <option value="recent">{{ t("share.sortRecent") }}</option>
              </select>
            </div>
          </div>

          <EmptyState
            v-if="filteredShares.length === 0"
            icon="share"
            :title="t('share.emptyFilter')"
          />
          <div
            v-else
            class="overflow-hidden rounded-2xl border border-line/60 bg-panel/80 shadow-depth-card"
          >
            <div
              v-for="entry in filteredShares"
              :key="entry.key"
              class="list-row items-start gap-3"
              :class="{
                'is-selected': simpleBulkActive && selectedShares.includes(entry.key),
                'opacity-80': entry.status !== 'active',
              }"
            >
              <label v-if="simpleBulkActive" class="flex shrink-0 items-center" @click.stop>
                <input
                  type="checkbox"
                  class="h-4 w-4 accent-accent"
                  :checked="selectedShares.includes(entry.key)"
                  :aria-label="t('library.selectShare')"
                  @change="toggleShareSelection(entry.key)"
                />
              </label>
              <button
                type="button"
                class="min-w-0 flex-1 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus disabled:cursor-default"
                :disabled="!entry.sourceAvailable"
                :aria-label="`${entry.kind === 'collection' ? t('collect.openThread') : t('share.openSource')}: ${entry.title}`"
                @click="openShareSource(entry)"
              >
                <p
                  class="line-clamp-1 whitespace-pre-wrap break-words text-body"
                  :class="entry.status === 'active' ? 'text-fg' : 'text-muted'"
                >
                  {{ entry.title }}
                </p>
                <div class="mt-1 flex flex-wrap items-center gap-1.5 text-meta">
                  <span class="chip min-h-0 px-2 py-0.5 text-caption">
                    {{ entry.scopeLabel }}
                  </span>
                  <ShareStatusMeta
                    v-if="entry.kind === 'share'"
                    :link="asShareLink(entry)"
                  />
                  <CollectionStatusMeta v-else :link="asCollectionLink(entry)" />
                </div>
                <div class="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-meta text-muted">
                  <span v-if="entry.sourceMeta">{{ entry.sourceMeta }}</span>
                  <span>
                    {{
                      entry.lastActivityAt
                        ? entry.kind === "collection"
                          ? t("collect.lastSubmitted", {
                              time: formatDateTime(entry.lastActivityAt),
                            })
                          : t("share.lastViewed", {
                              time: formatDateTime(entry.lastActivityAt),
                            })
                        : entry.kind === "collection"
                          ? t("collect.neverSubmitted")
                          : t("share.neverViewed")
                    }}
                  </span>
                  <span>{{ shareExpiry(entry.expiresAt) }}</span>
                  <span v-if="entry.createdAt">
                    {{ t("share.createdAt", { time: formatDateTime(entry.createdAt) }) }}
                  </span>
                </div>
                <p class="mt-1 truncate font-mono text-meta text-muted">{{ entry.urlPath }}</p>
              </button>
              <div
                v-if="!simpleBulkActive"
                class="flex shrink-0 flex-col items-stretch gap-1.5 sm:flex-row sm:items-center sm:justify-end"
              >
                <AppButton size="sm" @click="copyEntry(entry)">
                  {{ t("share.copy") }}
                </AppButton>
                <AppButton
                  v-if="entry.kind === 'collection'"
                  size="sm"
                  variant="ghost"
                  :loading="togglingCollectionKey === entry.key"
                  :disabled="
                    togglingCollectionKey === entry.key ||
                    revokingShareToken === entry.key
                  "
                  @click="toggleCollection(entry)"
                >
                  {{
                    entry.status === "paused"
                      ? t("collect.resume")
                      : t("collect.pause")
                  }}
                </AppButton>
                <AppButton
                  size="sm"
                  variant="danger"
                  :loading="revokingShareToken === entry.key"
                  :disabled="
                    revokingShareToken === entry.key ||
                    togglingCollectionKey === entry.key
                  "
                  @click="revokeEntry(entry)"
                >
                  {{
                    entry.kind === "collection"
                      ? t("collect.revoke")
                      : t("library.shareRevoke")
                  }}
                </AppButton>
              </div>
            </div>
          </div>
        </template>
      </template>

      <template v-else-if="showMessages">
        <ListSkeleton
          v-if="showSkeleton && showLoading"
          variant="rows"
          :count="4"
          :label="t('common.loading')"
        />
        <div v-else-if="showLoading" class="min-h-[8rem]" aria-hidden="true"></div>
        <ErrorState
          v-else-if="failed"
          :title="t('library.loadFailed')"
          :retry-label="t('common.retry')"
          @retry="loadCurrent"
        />
        <EmptyState
          v-else-if="items.length === 0"
          :icon="emptyIcon"
          :title="emptyMessage"
        />
        <div v-else class="overflow-hidden rounded-2xl border border-line/60 bg-panel/80 shadow-depth-card">
          <div
            v-for="m in items"
            :key="m.id"
            role="button"
            tabindex="0"
            class="list-row state-layer cursor-pointer items-start sm:items-center"
            :class="{ 'is-selected': !selection.isStale && selection.ids.includes(m.id) }"
            @click="openDetail(m.id)"
            @keydown.enter.self="openDetail(m.id)"
            @keydown.space.self.prevent="openDetail(m.id)"
          >
            <label v-if="selection.active" class="flex shrink-0 items-center" @click.stop>
              <input
                type="checkbox"
                class="h-4 w-4 accent-accent"
                :checked="!selection.isStale && selection.ids.includes(m.id)"
                :aria-label="t('chat.selectMessage')"
                @change="selection.toggle(m.id)"
              />
            </label>
            <div class="min-w-0 flex-1">
              <p class="line-clamp-2 whitespace-pre-wrap break-words text-body text-fg sm:line-clamp-1">
                {{ summary(m) }}
              </p>
              <div class="mt-0.5 flex flex-wrap items-center gap-x-2 text-meta text-muted">
                <span>{{ m.sender_name || t("chat.unknownSource") }}</span>
                <span>· {{ formatDateTime(m.date) }}</span>
              </div>
            </div>
          </div>
        </div>
        <div
          v-if="active === 'favorites' && favoritesHasMore"
          class="mt-3 flex justify-center"
        >
          <AppButton
            size="sm"
            :loading="loadingMoreFavorites"
            :disabled="loadingMoreFavorites"
            @click="loadMoreFavorites"
          >
            {{ loadingMoreFavorites ? t("chat.loadingMore") : t("chat.loadMore") }}
          </AppButton>
        </div>
      </template>

      <template v-else-if="active === 'tags' && !tagsLoading && !tagsFailed">
        <EmptyState icon="tag" :title="emptyMessage" />
      </template>

      <template
        v-else-if="
          active === 'folders' &&
          !foldersLoading &&
          !foldersFailed &&
          !foldersList.length
        "
      >
        <EmptyState icon="folder" :title="emptyMessage" />
      </template>
    </div>

    <div
      v-if="simpleBulkActive"
      class="shrink-0 border-t border-line/60 bg-panel/95 px-3 py-2 backdrop-blur-xl sm:px-4 md:rounded-t-2xl md:border"
      role="region"
      :aria-label="t('chat.bulkActions')"
    >
      <div class="flex flex-wrap items-center gap-2">
        <span class="text-meta font-medium text-fg" aria-live="polite">
          {{ t("chat.bulkSelected", { count: simpleBulkCount }) }}
        </span>
        <div class="ml-auto flex flex-wrap items-center gap-2">
          <button
            type="button"
            class="text-meta font-medium text-accent hover:underline disabled:opacity-50"
            :disabled="isRemindersTab ? remindersList.length === 0 : filteredShares.length === 0"
            @click="selectAllSimpleBulk"
          >
            {{ t("chat.bulkSelectAll") }}
          </button>
          <button
            type="button"
            class="text-meta text-muted transition-colors hover:text-fg"
            @click="cancelSimpleBulk"
          >
            {{ t("chat.bulkCancel") }}
          </button>
          <AppButton
            size="sm"
            variant="danger"
            :disabled="simpleBulkBusy || simpleBulkCount === 0"
            :loading="simpleBulkBusy"
            @click="runSimpleBulkAction"
          >
            {{
              isRemindersTab
                ? t("library.bulkDeleteReminders")
                : t("library.bulkRevokeShares")
            }}
          </AppButton>
        </div>
      </div>
      <p v-if="simpleBulkError" class="mt-1 text-meta text-danger" role="alert">
        {{ simpleBulkError }}
      </p>
    </div>

    <MessageDetail
      v-if="detailId !== null"
      :message-id="detailId"
      @close="onDetailClose"
      @changed="onDetailChanged"
      @deleted="onDetailDeleted"
    />
  </div>
</template>