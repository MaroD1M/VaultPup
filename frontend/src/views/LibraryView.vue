<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { api, type Folder, type Reminder, type ShareLink, type Tag } from "../lib/api";
import { contentTypeLabel, useI18n } from "../lib/i18n";
import { formatDateTime } from "../lib/datetime";
import MessageDetail from "../components/MessageDetail.vue";
import ShareLinkPanel from "../components/ShareLinkPanel.vue";
import BulkActionBar from "../components/BulkActionBar.vue";
import { useSelectionStore } from "../stores/selection";
import PageHeader from "../components/ui/PageHeader.vue";
import AppButton from "../components/ui/AppButton.vue";
import EmptyState from "../components/ui/EmptyState.vue";
import ErrorState from "../components/ui/ErrorState.vue";
import ListSkeleton from "../components/ui/ListSkeleton.vue";
import { confirmDialog } from "../lib/confirm";
import { showToast } from "../lib/toast";

interface Msg {
  id: number;
  content_type: string;
  text: string | null;
  caption: string | null;
  date: string;
  sender_name: string | null;
}

type Tab = "favorites" | "tags" | "folders" | "reminders" | "shares";

const { t } = useI18n();
const selection = useSelectionStore();

const active = ref<Tab>("favorites");
const messageTabs: Tab[] = ["favorites", "tags", "folders"];
const isMessageTab = computed(() => messageTabs.includes(active.value));
const isRemindersTab = computed(() => active.value === "reminders");
const isSharesTab = computed(() => active.value === "shares");
const items = ref<Msg[]>([]);
const loading = ref(false);
const failed = ref(false);
const detailId = ref<number | null>(null);
const favoritesHasMore = ref(false);
const favoritesOffset = ref(0);
const loadingMoreFavorites = ref(false);
let loadSeq = 0;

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
const sharesLoading = ref(false);
const sharesFailed = ref(false);
const revokingShareToken = ref<string | null>(null);
const shareActionError = ref("");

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

async function loadTagsList() {
  if (tagsLoaded.value) return;
  tagsLoading.value = true;
  tagsFailed.value = false;
  try {
    const data = await api.listTags();
    tagsList.value = data.items || [];
    tagsLoaded.value = true;
  } catch {
    tagsFailed.value = true;
  } finally {
    tagsLoading.value = false;
  }
}

async function loadFoldersList(force = false) {
  if (foldersLoaded.value && !force) return;
  foldersLoading.value = true;
  foldersFailed.value = false;
  try {
    const data = await api.listFolders();
    foldersList.value = data.items || [];
    foldersLoaded.value = true;
  } catch {
    foldersFailed.value = true;
  } finally {
    foldersLoading.value = false;
  }
}

async function loadRemindersList() {
  remindersLoading.value = true;
  remindersFailed.value = false;
  try {
    const data = await api.listReminders("pending", 100);
    remindersList.value = data.items || [];
  } catch {
    remindersFailed.value = true;
    remindersList.value = [];
  } finally {
    remindersLoading.value = false;
  }
}

async function loadShares() {
  sharesLoading.value = true;
  sharesFailed.value = false;
  shareActionError.value = "";
  try {
    const data = await api.listShares();
    sharesList.value = data.items || [];
  } catch {
    sharesFailed.value = true;
    sharesList.value = [];
  } finally {
    sharesLoading.value = false;
  }
}

async function revokeShare(token: string) {
  if (revokingShareToken.value != null) return;
  const ok = await confirmDialog({ message: t("library.shareRevokeConfirm"), danger: true });
  if (!ok) return;
  revokingShareToken.value = token;
  shareActionError.value = "";
  try {
    await api.revokeShare(token);
    await loadShares();
  } catch {
    shareActionError.value = t("library.shareRevokeFailed");
  } finally {
    revokingShareToken.value = null;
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

function shareExpiry(link: ShareLink): string {
  if (!link.expires_at) return t("share.never");
  return t("share.expiresAt", { time: formatDateTime(link.expires_at) });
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
    const tokens = sharesList.value.map((item) => item.token);
    if (tokens.length > 200) {
      showToast(t("library.bulkShareLimit", { max: 200 }), "error");
    }
    selectedShares.value = tokens.slice(0, 200);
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
      const res = await api.bulkRevokeShares([...selectedShares.value]);
      showToast(t("library.bulkRevokeSharesDone", { count: res.revoked }));
      cancelSimpleBulk();
      await loadShares();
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

async function loadCurrent() {
  const seq = ++loadSeq;
  const tab = active.value;
  failed.value = false;
  if (tab === "shares") return;
  if (tab === "reminders") {
    await loadRemindersList();
    return;
  }
  if (tab === "favorites") {
    loading.value = true;
    favoritesHasMore.value = false;
    favoritesOffset.value = 0;
    try {
      const data = await api.listFavorites(200, 0);
      if (seq !== loadSeq || active.value !== "favorites") return;
      items.value = data.items || [];
      favoritesOffset.value = items.value.length;
      favoritesHasMore.value = Boolean(data.has_more);
    } catch {
      if (seq === loadSeq && active.value === "favorites") {
        failed.value = true;
        items.value = [];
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
    loading.value = true;
    try {
      const data = await api.listTagMessages(tagId, 50);
      if (seq !== loadSeq || active.value !== "tags" || selectedTagId.value !== tagId) return;
      items.value = data.items || [];
    } catch {
      if (seq === loadSeq && active.value === "tags" && selectedTagId.value === tagId) {
        failed.value = true;
        items.value = [];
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
  loading.value = true;
  try {
    const data = await api.listFolderMessages(folderId, 50);
    if (seq !== loadSeq || active.value !== "folders" || selectedFolderId.value !== folderId) return;
    items.value = data.items || [];
  } catch {
    if (seq === loadSeq && active.value === "folders" && selectedFolderId.value === folderId) {
      failed.value = true;
      items.value = [];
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
    items.value = [
      ...items.value,
      ...(data.items || []).filter((item) => !seen.has(item.id)),
    ];
    favoritesOffset.value += (data.items || []).length;
    favoritesHasMore.value = Boolean(data.has_more);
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

function onDetailDeleted() {
  detailId.value = null;
  void loadCurrent();
}

function summary(m: Msg): string {
  return m.text || m.caption || `[${contentTypeLabel(m.content_type)}]`;
}

watch(active, async (tab) => {
  cancelSimpleBulk();
  if (!messageTabs.includes(tab)) selection.stop();
  if (messageTabs.includes(tab)) items.value = [];
  favoritesHasMore.value = false;
  favoritesOffset.value = 0;
  if (tab === "tags") await loadTagsList();
  if (tab === "folders") await loadFoldersList();
  if (tab === "shares") {
    await loadShares();
    return;
  }
  void loadCurrent();
});

watch(selectedFolderId, () => {
  folderShareOpen.value = false;
  folderRename.value = selectedFolder.value?.name ?? "";
  folderMoveSelection.value = "";
  folderActionError.value = "";
});

onMounted(() => {
  void loadCurrent();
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
      <div class="workspace-form flex gap-1">
      <button
        v-for="tab in tabs"
        :key="tab.key"
        type="button"
        class="shrink-0 rounded-full px-3.5 py-1.5 text-body transition-colors"
        :class="
          active === tab.key
            ? 'bg-accent/10 font-medium text-accent'
            : 'text-muted hover:bg-panel2/70 hover:text-fg'
        "
        :aria-pressed="active === tab.key"
        @click="active = tab.key"
      >
        {{ t(tab.label) }}
      </button>
      </div>
    </div>

    <div class="workspace-form flex-1 overflow-y-auto px-4 py-5 sm:px-6 sm:py-6">
      <div
        v-if="active === 'tags' && (tagsLoading || tagsFailed || tagsList.length)"
        class="mb-3"
      >
        <p v-if="tagsLoading" class="text-meta text-muted">{{ t("common.loading") }}</p>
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
        <p v-if="foldersLoading" class="text-meta text-muted">{{ t("common.loading") }}</p>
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
        <ErrorState
          v-else-if="sharesFailed"
          :title="t('library.loadFailed')"
          :retry-label="t('common.retry')"
          @retry="loadShares"
        />
        <EmptyState
          v-else-if="sharesList.length === 0"
          icon="share"
          :title="t('library.emptyShares')"
        />
        <div v-else class="space-y-2">
          <div class="overflow-hidden rounded-2xl border border-line/60 bg-panel/80 shadow-depth-card">
            <div
              v-for="link in sharesList"
              :key="link.token"
              class="list-row items-start gap-3"
              :class="{ 'is-selected': simpleBulkActive && selectedShares.includes(link.token) }"
            >
              <label v-if="simpleBulkActive" class="flex shrink-0 items-center" @click.stop>
                <input
                  type="checkbox"
                  class="h-4 w-4 accent-accent"
                  :checked="selectedShares.includes(link.token)"
                  :aria-label="t('library.selectShare')"
                  @change="toggleShareSelection(link.token)"
                />
              </label>
              <div class="min-w-0 flex-1">
                <div class="flex flex-wrap items-center gap-1.5 text-meta">
                  <span class="rounded-full bg-panel2 px-2 py-0.5 text-fg2">
                    {{ shareScope(link) }}
                  </span>
                  <span class="truncate font-mono text-muted">/s/{{ link.token }}</span>
                </div>
                <p class="mt-0.5 text-meta text-muted">{{ shareExpiry(link) }}</p>
              </div>
              <AppButton
                v-if="!simpleBulkActive"
                size="sm"
                variant="danger"
                class="shrink-0"
                :loading="revokingShareToken === link.token"
                :disabled="revokingShareToken === link.token"
                @click="revokeShare(link.token)"
              >
                {{ t("library.shareRevoke") }}
              </AppButton>
            </div>
          </div>
          <p v-if="shareActionError" class="text-meta text-danger">{{ shareActionError }}</p>
        </div>
      </template>

      <template v-else-if="showMessages">
        <ListSkeleton
          v-if="showSkeleton && showLoading"
          variant="rows"
          :count="4"
          :label="t('common.loading')"
        />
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
            :disabled="isRemindersTab ? remindersList.length === 0 : sharesList.length === 0"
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
      @close="detailId = null"
      @changed="loadCurrent"
      @deleted="onDetailDeleted"
    />
  </div>
</template>