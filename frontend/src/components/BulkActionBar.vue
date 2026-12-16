<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { api, type Folder } from "../lib/api";
import { useI18n } from "../lib/i18n";
import { useSelectionStore } from "../stores/selection";
import AppButton from "./ui/AppButton.vue";
import AppIcon from "./ui/AppIcon.vue";
import IconButton from "./ui/IconButton.vue";
import { confirmDialog } from "../lib/confirm";

const props = withDefaults(
  defineProps<{
    selectAllAvailable?: boolean;
  }>(),
  { selectAllAvailable: true },
);

const emit = defineEmits<{
  (e: "changed"): void;
  (e: "deleted", ids: number[]): void;
  (e: "selectAll"): void;
}>();

const selection = useSelectionStore();
const { t } = useI18n();
const canAct = computed(() => selection.count > 0 && !selection.isStale);
const sourceLabel = computed(
  () => selection.activeScopeLabel || t("chat.bulkUnknownSource"),
);
const folders = ref<Folder[]>([]);
const tag = ref("");
const folderId = ref<number | null>(null);
const busy = ref(false);
const moreOpen = ref(false);
const notice = ref("");
const undoIds = ref<number[]>([]);
const toastMessage = ref("");
let undoTimer: number | undefined;
let noticeTimer: number | undefined;
let toastTimer: number | undefined;
const dockEl = ref<HTMLElement | null>(null);
const dockHeight = ref(0);
const dockBaseHeight = ref(0);
let dockObserver: ResizeObserver | undefined;

const dockStyle = computed(() => ({
  "--bulk-dock-base": `${dockBaseHeight.value}px`,
}));
const toastStyle = computed(() => ({
  "--bulk-dock-height": `${dockHeight.value}px`,
}));

function measureDock(forceBase = false) {
  if (!dockEl.value) return;
  const height = dockEl.value.getBoundingClientRect().height;
  dockHeight.value = height;
  if (forceBase || !moreOpen.value) dockBaseHeight.value = height;
}

function startDockObserver() {
  if (!dockEl.value) return;
  measureDock(true);
  if (typeof ResizeObserver === "undefined") return;
  if (!dockObserver) dockObserver = new ResizeObserver(() => measureDock());
  dockObserver.observe(dockEl.value);
}

function stopDockObserver() {
  dockObserver?.disconnect();
  dockObserver = undefined;
  dockHeight.value = 0;
  dockBaseHeight.value = 0;
}

async function loadFolders() {
  try {
    folders.value = (await api.listFolders()).items || [];
  } catch {
    folders.value = [];
  }
}

function flash(message: string) {
  notice.value = message;
  window.clearTimeout(noticeTimer);
  noticeTimer = window.setTimeout(() => {
    if (notice.value === message) notice.value = "";
  }, 3200);
}

async function favorite() {
  if (!canAct.value || busy.value) return;
  busy.value = true;
  try {
    const res = await api.bulkFavorite(selection.ids, true);
    flash(t("chat.bulkFavoriteDone", { count: res.changed }));
    emit("changed");
  } catch (error: any) {
    flash(error?.message || t("common.failed"));
  } finally {
    busy.value = false;
  }
}

async function addTag() {
  const value = tag.value.trim();
  if (!value || !canAct.value || busy.value) return;
  busy.value = true;
  try {
    const res = await api.bulkTag(selection.ids, value);
    tag.value = "";
    flash(t("chat.bulkTagDone", { count: res.added }));
    emit("changed");
  } catch (error: any) {
    flash(error?.message || t("common.failed"));
  } finally {
    busy.value = false;
  }
}

async function addFolder() {
  if (folderId.value == null || !canAct.value || busy.value) return;
  busy.value = true;
  try {
    const res = await api.bulkFolder(selection.ids, folderId.value);
    flash(t("chat.bulkFolderDone", { count: res.added }));
    emit("changed");
  } catch (error: any) {
    flash(error?.message || t("common.failed"));
  } finally {
    busy.value = false;
  }
}

async function exportAs(format: "json" | "package") {
  if (!canAct.value || busy.value) return;
  busy.value = true;
  try {
    const blob = await api.bulkExport(selection.ids, format);
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-");
    link.href = url;
    link.download = `vaultpup-selected-${stamp}.${format === "package" ? "zip" : "json"}`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    flash(t(format === "package" ? "chat.bulkPackageExported" : "chat.bulkExported", {
      count: selection.count,
    }));
  } catch (error: any) {
    flash(error?.message || t("common.failed"));
  } finally {
    busy.value = false;
  }
}

async function moveToTrash() {
  if (!canAct.value || busy.value) return;
  const ok = await confirmDialog({
    message: t("chat.bulkDeleteConfirm", { count: selection.count }),
    danger: true,
  });
  if (!ok) return;
  const ids = [...selection.ids];
  busy.value = true;
  try {
    const res = await api.bulkDelete(ids);
    undoIds.value = ids;
    toastMessage.value = t("chat.bulkDeleteDone", { count: res.deleted });
    selection.stop();
    window.clearTimeout(toastTimer);
    window.clearTimeout(undoTimer);
    undoTimer = window.setTimeout(() => {
      undoIds.value = [];
      toastMessage.value = "";
    }, 8000);
    emit("deleted", ids);
  } catch (error: any) {
    flash(error?.message || t("common.failed"));
  } finally {
    busy.value = false;
  }
}

async function undoDelete() {
  if (!undoIds.value.length || busy.value) return;
  busy.value = true;
  try {
    await Promise.all(undoIds.value.map((id) => api.restoreMessage(id)));
    undoIds.value = [];
    toastMessage.value = t("chat.bulkUndoDone");
    window.clearTimeout(undoTimer);
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => (toastMessage.value = ""), 3000);
    emit("changed");
  } catch (error: any) {
    flash(error?.message || t("common.failed"));
  } finally {
    busy.value = false;
  }
}

onMounted(async () => {
  void loadFolders();
  if (selection.active) {
    await nextTick();
    startDockObserver();
  }
});

watch(
  () => selection.active,
  async (active) => {
    if (!active) {
      stopDockObserver();
      return;
    }
    await nextTick();
    startDockObserver();
  },
);

watch(moreOpen, async () => {
  await nextTick();
  measureDock();
});

onBeforeUnmount(() => {
  window.clearTimeout(undoTimer);
  window.clearTimeout(noticeTimer);
  window.clearTimeout(toastTimer);
  stopDockObserver();
});
</script>

<template>
  <div v-if="selection.active" class="bulk-region" :style="dockStyle">
    <div
      ref="dockEl"
      class="bulk-dock border-t border-line/60 bg-panel/95 backdrop-blur-xl md:rounded-t-2xl md:border-b md:border-t"
      role="region"
      :aria-label="t('chat.bulkActions')"
    >
      <div class="toolbar bulk-toolbar min-h-0 py-1.5">
        <span class="text-meta font-medium text-fg" aria-live="polite">
          {{ t("chat.bulkSelected", { count: selection.count }) }}
        </span>
        <span
          class="chip hidden max-w-[12rem] md:inline-flex"
          :title="t('chat.bulkSource', { label: sourceLabel })"
          :aria-label="t('chat.bulkSource', { label: sourceLabel })"
        >
          <span class="min-w-0 truncate">{{ sourceLabel }}</span>
        </span>
        <div class="ml-auto flex items-center gap-2">
          <button
            v-if="props.selectAllAvailable"
            type="button"
            class="bulk-select-all text-meta font-medium text-accent hover:underline"
            @click="emit('selectAll')"
          >
            {{ t("chat.bulkSelectAll") }}
          </button>
          <IconButton
            icon="close"
            :label="t('chat.bulkCancel')"
            :size="15"
            @click="selection.stop()"
          />
        </div>
      </div>

      <div
        v-if="selection.isStale"
        class="bulk-stale mx-3 mb-2 rounded-lg border border-warning/40 bg-warning/10 px-2 py-1 text-meta text-warning sm:mx-4"
        role="alert"
      >
        {{ t("chat.bulkStale", { count: selection.count }) }}
      </div>

      <div class="bulk-actions flex flex-wrap items-center gap-1.5 px-3 pb-2 sm:px-4">
        <AppButton size="sm" :disabled="busy || !canAct" @click="favorite">
          <AppIcon name="star" :size="14" class="opacity-80" />
          {{ t("chat.bulkFavorite") }}
        </AppButton>
        <AppButton
          size="sm"
          :disabled="!canAct"
          :aria-expanded="moreOpen"
          aria-controls="bulk-more"
          @click="moreOpen = !moreOpen"
        >
          <AppIcon :name="moreOpen ? 'chevron-down' : 'chevron-right'" :size="14" class="opacity-80" />
          {{ moreOpen ? t("chat.bulkLess") : t("chat.bulkMore") }}
        </AppButton>
        <AppButton
          size="sm"
          variant="danger"
          class="ml-auto"
          :disabled="busy || !canAct"
          @click="moveToTrash"
        >
          <AppIcon name="trash" :size="14" class="opacity-80" />
          {{ t("chat.bulkDelete") }}
        </AppButton>
      </div>

      <div
        v-if="moreOpen"
        id="bulk-more"
        class="bulk-more grid gap-1.5 border-t border-line px-3 py-2 sm:grid-cols-2 sm:px-4 lg:grid-cols-4"
      >
        <div class="flex items-center gap-1">
          <input
            v-model="tag"
            class="input h-9 min-w-0 flex-1 text-meta"
            :disabled="!canAct"
            :placeholder="t('chat.bulkTagPlaceholder')"
            :aria-label="t('chat.bulkTagPlaceholder')"
            @keydown.enter.prevent="addTag"
          />
          <AppButton size="sm" :disabled="busy || !canAct || !tag.trim()" @click="addTag">
            {{ t("chat.bulkAddTag") }}
          </AppButton>
        </div>
        <div class="flex items-center gap-1">
          <select
            v-model="folderId"
            class="input h-9 min-w-0 flex-1 text-meta"
            :disabled="!canAct"
            :aria-label="t('chat.bulkAddFolder')"
          >
            <option :value="null">{{ t("detail.selectFolder") }}</option>
            <option v-for="folder in folders" :key="folder.id" :value="folder.id">{{ folder.name }}</option>
          </select>
          <AppButton size="sm" :disabled="busy || !canAct || folderId == null" @click="addFolder">
            {{ t("chat.bulkAddFolder") }}
          </AppButton>
        </div>
        <AppButton size="sm" :disabled="busy || !canAct" @click="exportAs('json')">
          {{ t("chat.bulkExport") }}
        </AppButton>
        <AppButton size="sm" :disabled="busy || !canAct" @click="exportAs('package')">
          {{ t("chat.bulkExportZip") }}
        </AppButton>
      </div>

      <p v-if="notice" class="bulk-notice px-3 pb-2 text-meta text-warning sm:px-4" role="status" aria-live="polite">
        {{ notice }}
      </p>
    </div>
  </div>

  <div
    v-if="undoIds.length || toastMessage"
    class="undo-toast fixed inset-x-3 z-toast flex items-center gap-3 rounded-2xl border border-line/60 bg-panel/95 p-3 shadow-depth-overlay backdrop-blur-xl md:left-auto md:right-6 md:w-80"
    :style="toastStyle"
    role="status"
    aria-live="polite"
  >
    <p class="min-w-0 flex-1 text-meta text-fg2">{{ toastMessage }}</p>
    <AppButton
      v-if="undoIds.length"
      size="sm"
      variant="primary"
      :loading="busy"
      @click="undoDelete"
    >
      {{ t("chat.bulkUndo", { count: undoIds.length }) }}
    </AppButton>
  </div>
</template>

<style scoped>
.undo-toast {
  bottom: calc(
    56px + env(safe-area-inset-bottom) + var(--bulk-dock-height, 0px) + 8px
  );
}
@media (min-width: 768px) {
  .undo-toast {
    bottom: 1.5rem;
  }
}
@media (max-width: 767.98px) {
  .bulk-region {
    order: 99;
    flex: none;
    min-height: var(--bulk-dock-base, 0px);
  }
  .bulk-dock {
    position: fixed;
    left: 0;
    right: 0;
    bottom: calc(56px + env(safe-area-inset-bottom));
    z-index: 30;
    display: flex;
    flex-direction: column;
    max-height: calc(100vh - 56px - env(safe-area-inset-bottom));
    max-height: calc(100dvh - 56px - env(safe-area-inset-bottom));
    overflow: hidden;
    box-shadow: 0 -12px 32px -24px rgb(var(--color-shadow) / 0.5);
  }
  .bulk-dock .bulk-toolbar {
    flex: none;
    min-height: 44px;
    padding-top: 0;
    padding-bottom: 0;
  }
  .bulk-dock .bulk-select-all {
    display: inline-flex;
    min-height: 44px;
    align-items: center;
    padding-left: 0.5rem;
    padding-right: 0.5rem;
  }
  .bulk-dock :deep(.icon-btn) {
    min-height: 44px;
    min-width: 44px;
  }
  .bulk-dock .bulk-actions {
    order: 1;
    flex: none;
    padding-top: 0.25rem;
    padding-bottom: 0.375rem;
  }
  .bulk-dock .bulk-actions :deep(.btn) {
    min-height: 44px;
  }
  .bulk-dock .bulk-stale,
  .bulk-dock .bulk-notice {
    flex: none;
  }
  .bulk-dock .bulk-more {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    overscroll-behavior: contain;
  }
  .bulk-dock .bulk-more :deep(.input) {
    min-height: 44px;
  }
  .bulk-dock .bulk-more :deep(.btn) {
    min-height: 44px;
  }
  .undo-toast :deep(.btn) {
    min-height: 44px;
  }
}
</style>