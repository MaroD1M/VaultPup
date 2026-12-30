<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { api, type LocalTrashItem, type PublicMessage } from "../lib/api";
import { contentTypeLabel, useI18n } from "../lib/i18n";
import { formatDateTime } from "../lib/datetime";
import PageHeader from "../components/ui/PageHeader.vue";
import AppButton from "../components/ui/AppButton.vue";
import IconButton from "../components/ui/IconButton.vue";
import EmptyState from "../components/ui/EmptyState.vue";
import ErrorState from "../components/ui/ErrorState.vue";
import ListSkeleton from "../components/ui/ListSkeleton.vue";
import { confirmDialog } from "../lib/confirm";

type SourceTrashMessage = PublicMessage & { deleted_at: string | null; kind?: "message" };
type TrashItem = ({ kind: "message" } & SourceTrashMessage) | LocalTrashItem;
type TrashKindFilter = "all" | "message" | "local_message" | "local_reply" | "local_thread";

const { t } = useI18n();
const router = useRouter();
const items = ref<TrashItem[]>([]);
const selectedKeys = ref<string[]>([]);
const loading = ref(true);
const failed = ref(false);
const busyKey = ref<string | null>(null);
const batchBusy = ref(false);
const notice = ref("");
const kindFilter = ref<TrashKindFilter>("all");
const keyword = ref("");
const nextOffset = ref<number | null>(null);
const loadingMore = ref(false);
const loadMoreFailed = ref(false);
let searchTimer: ReturnType<typeof setTimeout> | null = null;
const PAGE_SIZE = 50;

const allSelected = computed(
  () => items.value.length > 0 && selectedKeys.value.length === items.value.length,
);
const canBatch = computed(() => selectedKeys.value.length > 0 && !batchBusy.value);

function itemKey(item: TrashItem): string {
  return `${item.kind}:${item.id}`;
}

function kindLabel(item: TrashItem): string {
  if (item.kind === "message") return t("trash.kindMessage");
  if (item.kind === "local_message") return t("trash.kindLocalMessage");
  if (item.kind === "local_reply") return t("trash.kindLocalReply");
  return t("trash.kindLocalThread");
}

function titleOf(item: TrashItem): string {
  if (item.kind === "message") {
    return item.text || item.caption || `[${contentTypeLabel(item.content_type)}]`;
  }
  if (item.kind === "local_thread") return item.title || t("local.defaultTitle");
  const text = (item.text || "").trim();
  const hint = item.attachment_count
    ? `[${t("trash.attachments", { count: item.attachment_count })}]`
    : "";
  if (text && hint) return `${text} ${hint}`;
  return text || hint || t("trash.emptyContent");
}

function metaOf(item: TrashItem): string {
  if (item.kind === "message") {
    return item.sender_name || t("chat.unknownSource");
  }
  if (item.kind === "local_thread") {
    return t("trash.threadMessages", { count: item.message_count || 0 });
  }
  if (item.kind === "local_reply") {
    const parts = [item.author || t("chat.unknownSource")];
    if (item.message_text) parts.push(item.message_text);
    return parts.join(" · ");
  }
  const parts = [item.thread_title || "", item.author || ""].filter(Boolean);
  return parts.join(" · ") || t("chat.unknownSource");
}

function isSelected(item: TrashItem): boolean {
  return selectedKeys.value.includes(itemKey(item));
}

function toggle(item: TrashItem) {
  const key = itemKey(item);
  selectedKeys.value = isSelected(item)
    ? selectedKeys.value.filter((value) => value !== key)
    : [...selectedKeys.value, key];
}

function toggleAll() {
  selectedKeys.value = allSelected.value ? [] : items.value.map(itemKey);
}

function sortItems(list: TrashItem[]): TrashItem[] {
  return [...list].sort((a, b) => {
    const left = a.deleted_at ? Date.parse(a.deleted_at) : 0;
    const right = b.deleted_at ? Date.parse(b.deleted_at) : 0;
    if (left !== right) return right - left;
    return itemKey(b).localeCompare(itemKey(a));
  });
}

async function loadPage(offset: number, append: boolean) {
  const keywordValue = keyword.value.trim();
  if (kindFilter.value === "message") {
    const source = await api.listTrash(PAGE_SIZE, offset, keywordValue);
    const sourceItems = (source.items || []).map((item) => ({
      ...item,
      kind: "message" as const,
    }));
    items.value = append ? [...items.value, ...sourceItems] : sourceItems;
    nextOffset.value = source.next_offset ?? null;
    return;
  }
  if (kindFilter.value !== "all") {
    const local = await api.listLocalTrash(PAGE_SIZE, offset, kindFilter.value, keywordValue);
    const localItems = (local.items || []) as LocalTrashItem[];
    items.value = append ? [...items.value, ...localItems] : localItems;
    nextOffset.value = local.next_offset ?? null;
    return;
  }
  const candidate = Math.min(offset + PAGE_SIZE + 1, 1000);
  const [source, local] = await Promise.all([
    api.listTrash(candidate, 0, keywordValue),
    api.listLocalTrash(candidate, 0, "", keywordValue),
  ]);
  const sourceItems = (source.items || []).map((item) => ({ ...item, kind: "message" as const }));
  const merged = sortItems([...sourceItems, ...((local.items || []) as LocalTrashItem[])]);
  const page = merged.slice(offset, offset + PAGE_SIZE);
  items.value = append ? [...items.value, ...page] : page;
  nextOffset.value = merged.length > offset + PAGE_SIZE ? offset + PAGE_SIZE : null;
}

async function load() {
  loading.value = true;
  failed.value = false;
  loadMoreFailed.value = false;
  notice.value = "";
  nextOffset.value = null;
  selectedKeys.value = [];
  try {
    await loadPage(0, false);
  } catch {
    failed.value = true;
    items.value = [];
  } finally {
    loading.value = false;
  }
}

async function loadMore() {
  if (loadingMore.value || nextOffset.value == null) return;
  const offset = nextOffset.value;
  loadingMore.value = true;
  loadMoreFailed.value = false;
  try {
    await loadPage(offset, true);
  } catch {
    loadMoreFailed.value = true;
  } finally {
    loadingMore.value = false;
  }
}

async function restoreItem(item: TrashItem): Promise<unknown> {
  if (item.kind === "message") return api.restoreMessage(item.id);
  if (item.kind === "local_message") return api.restoreLocalThreadMessage(item.id);
  if (item.kind === "local_reply") return api.restoreLocalReply(item.id);
  return api.restoreLocalThread(item.id);
}

async function purgeItem(item: TrashItem): Promise<unknown> {
  if (item.kind === "message") return api.purgeMessage(item.id);
  if (item.kind === "local_message") return api.purgeLocalThreadMessage(item.id);
  if (item.kind === "local_reply") return api.purgeLocalReply(item.id);
  return api.purgeLocalThread(item.id);
}

async function restore(item: TrashItem) {
  if (busyKey.value != null || batchBusy.value) return;
  const key = itemKey(item);
  busyKey.value = key;
  notice.value = "";
  try {
    await restoreItem(item);
    items.value = items.value.filter((row) => itemKey(row) !== key);
    selectedKeys.value = selectedKeys.value.filter((value) => value !== key);
    if (nextOffset.value != null) nextOffset.value = Math.max(0, nextOffset.value - 1);
    notice.value = t("trash.restored");
  } catch (e: any) {
    notice.value = e?.message || t("common.failed");
  } finally {
    busyKey.value = null;
  }
}

async function purge(item: TrashItem) {
  if (busyKey.value != null || batchBusy.value) return;
  const key = itemKey(item);
  const ok = await confirmDialog({ message: t("trash.purgeConfirm"), danger: true });
  if (!ok) return;
  busyKey.value = key;
  notice.value = "";
  try {
    await purgeItem(item);
    items.value = items.value.filter((row) => itemKey(row) !== key);
    selectedKeys.value = selectedKeys.value.filter((value) => value !== key);
    if (nextOffset.value != null) nextOffset.value = Math.max(0, nextOffset.value - 1);
    notice.value = t("trash.purged");
  } catch (e: any) {
    notice.value = e?.message || t("common.failed");
  } finally {
    busyKey.value = null;
  }
}

async function restoreSelected() {
  if (!canBatch.value) return;
  const selected = items.value.filter((item) => selectedKeys.value.includes(itemKey(item)));
  batchBusy.value = true;
  notice.value = "";
  try {
    const results = await Promise.allSettled(selected.map((item) => restoreItem(item)));
    const ok = selected.filter((_, index) => results[index].status === "fulfilled");
    const failedKeys = selected
      .filter((_, index) => results[index].status === "rejected")
      .map(itemKey);
    const okKeys = ok.map(itemKey);
    items.value = items.value.filter((row) => !okKeys.includes(itemKey(row)));
    selectedKeys.value = failedKeys;
    if (nextOffset.value != null && okKeys.length) {
      nextOffset.value = Math.max(0, nextOffset.value - okKeys.length);
    }
    notice.value = failedKeys.length
      ? t("trash.batchPartial", { ok: ok.length, failed: failedKeys.length })
      : t("trash.restoredCount", { count: ok.length });
  } catch (e: any) {
    notice.value = e?.message || t("common.failed");
  } finally {
    batchBusy.value = false;
  }
}

async function purgeSelected() {
  if (!canBatch.value) return;
  const selected = items.value.filter((item) => selectedKeys.value.includes(itemKey(item)));
  const ok = await confirmDialog({
    message: t("trash.purgeSelectedConfirm", { count: selected.length }),
    danger: true,
  });
  if (!ok) return;
  batchBusy.value = true;
  notice.value = "";
  try {
    const results = await Promise.allSettled(selected.map((item) => purgeItem(item)));
    const okItems = selected.filter((_, index) => results[index].status === "fulfilled");
    const failedKeys = selected
      .filter((_, index) => results[index].status === "rejected")
      .map(itemKey);
    const okKeys = okItems.map(itemKey);
    items.value = items.value.filter((row) => !okKeys.includes(itemKey(row)));
    selectedKeys.value = failedKeys;
    if (nextOffset.value != null && okKeys.length) {
      nextOffset.value = Math.max(0, nextOffset.value - okKeys.length);
    }
    notice.value = failedKeys.length
      ? t("trash.batchPartial", { ok: okItems.length, failed: failedKeys.length })
      : t("trash.purgedCount", { count: okItems.length });
  } catch (e: any) {
    notice.value = e?.message || t("common.failed");
  } finally {
    batchBusy.value = false;
  }
}

watch(kindFilter, () => {
  void load();
});

watch(keyword, () => {
  if (searchTimer) clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    searchTimer = null;
    void load();
  }, 300);
});

onMounted(load);
onBeforeUnmount(() => {
  if (searchTimer) clearTimeout(searchTimer);
});
</script>

<template>
  <div class="flex h-full flex-col">
    <PageHeader :title="t('trash.title')" :back="true" :back-label="t('trash.back')" @back="router.push('/')">
      <template #actions>
        <IconButton
          icon="refresh"
          :label="t('common.refresh')"
          :disabled="loading || batchBusy"
          @click="load"
        />
      </template>
    </PageHeader>

    <div class="toolbar gap-2">
      <p class="text-meta text-warning">{{ t("trash.retentionHint") }}</p>
    </div>

    <div class="toolbar flex-wrap gap-2">
      <select
        v-model="kindFilter"
        class="input !min-h-9 !w-auto !rounded-full !bg-panel2/50 !py-1 text-meta"
        :aria-label="t('trash.kindFilter')"
      >
        <option value="all">{{ t("trash.kindAll") }}</option>
        <option value="message">{{ t("trash.kindMessage") }}</option>
        <option value="local_message">{{ t("trash.kindLocalMessage") }}</option>
        <option value="local_reply">{{ t("trash.kindLocalReply") }}</option>
        <option value="local_thread">{{ t("trash.kindLocalThread") }}</option>
      </select>
      <input
        v-model="keyword"
        type="search"
        class="input !min-h-9 min-w-0 flex-1 !rounded-full !bg-panel2/50 !py-1 text-meta"
        :placeholder="t('trash.searchPlaceholder')"
        :aria-label="t('trash.searchPlaceholder')"
      />
    </div>

    <p
      v-if="notice"
      class="border-b border-line bg-panel2 px-3 py-1.5 text-meta text-fg2 sm:px-4"
      role="status"
      aria-live="polite"
    >
      {{ notice }}
    </p>

    <div
      v-if="!loading && !failed && items.length"
      class="toolbar gap-2 bg-panel2/80"
      role="region"
      :aria-label="t('trash.batchActions')"
    >
      <label class="flex cursor-pointer items-center gap-2 text-meta text-fg2">
        <input
          type="checkbox"
          class="h-4 w-4 accent-accent"
          :checked="allSelected"
          :aria-label="t('trash.selectAll')"
          @change="toggleAll"
        />
        <span>{{ t("trash.selectAll") }}</span>
      </label>
      <span class="text-meta text-muted">
        {{ t("trash.selected", { count: selectedKeys.length, total: items.length }) }}
      </span>
      <div class="ml-auto flex items-center gap-1.5">
        <AppButton
          size="sm"
          :disabled="!canBatch"
          @click="restoreSelected"
        >
          {{ t("trash.restoreSelected") }}
        </AppButton>
        <AppButton
          size="sm"
          variant="danger"
          :disabled="!canBatch"
          @click="purgeSelected"
        >
          {{ t("trash.purgeSelected") }}
        </AppButton>
      </div>
    </div>

    <div class="min-h-0 flex-1 overflow-y-auto px-4 py-5 sm:px-6 sm:py-6">
      <div class="workspace-form">
        <ListSkeleton
          v-if="loading"
          variant="rows"
          :count="4"
          :label="t('common.loading')"
        />
        <ErrorState
          v-else-if="failed"
          :title="t('trash.loadFailed')"
          :retry-label="t('common.retry')"
          @retry="load"
        />
        <EmptyState
          v-else-if="items.length === 0"
          icon="trash"
          :title="t('trash.empty')"
        />
        <div v-else class="overflow-hidden rounded-2xl border border-line/60 bg-panel/80 shadow-depth-card">
          <article
            v-for="item in items"
            :key="itemKey(item)"
            class="list-row state-layer cursor-pointer items-start gap-3 px-4 py-3"
            :class="{ 'is-selected': isSelected(item) }"
            @click="toggle(item)"
          >
            <input
              type="checkbox"
              class="mt-0.5 h-4 w-4 shrink-0 accent-accent"
              :checked="isSelected(item)"
              :aria-label="t('chat.selectMessage')"
              @click.stop
              @change="toggle(item)"
            />
            <div class="flex min-w-0 flex-1 flex-col gap-1 sm:flex-row sm:items-center">
              <div class="min-w-0 flex-1">
                <p class="line-clamp-2 whitespace-pre-wrap break-words text-body text-fg sm:line-clamp-1">
                  {{ titleOf(item) }}
                </p>
                <div class="mt-0.5 flex flex-wrap items-center gap-x-2 text-meta text-muted">
                  <span class="rounded-full border border-line/70 px-1.5 py-0.5">{{ kindLabel(item) }}</span>
                  <span>{{ metaOf(item) }}</span>
                  <span>· {{ item.deleted_at ? formatDateTime(item.deleted_at) : t("common.unknown") }}</span>
                  <span class="tabular-nums">#{{ item.id }}</span>
                </div>
              </div>
              <div class="flex shrink-0 flex-wrap items-center gap-1.5" @click.stop>
                <AppButton
                  size="sm"
                  :loading="busyKey === itemKey(item)"
                  :disabled="busyKey != null || batchBusy"
                  @click="restore(item)"
                >
                  {{ t("trash.restore") }}
                </AppButton>
                <AppButton
                  size="sm"
                  variant="danger"
                  :disabled="busyKey != null || batchBusy"
                  @click="purge(item)"
                >
                  {{ t("trash.purge") }}
                </AppButton>
              </div>
            </div>
          </article>
        </div>
        <div v-if="nextOffset != null" class="mt-3 flex flex-col items-center gap-1">
          <AppButton size="sm" :loading="loadingMore" :disabled="loadingMore" @click="loadMore">
            {{ loadingMore ? t("trash.loadingMore") : t("trash.loadMore") }}
          </AppButton>
          <p v-if="loadMoreFailed" class="text-meta text-danger" role="alert">
            {{ t("trash.loadMoreFailed") }}
          </p>
        </div>
      </div>
    </div>
  </div>
</template>
