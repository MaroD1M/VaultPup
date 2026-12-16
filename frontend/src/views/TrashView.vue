<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { api, type PublicMessage } from "../lib/api";
import { contentTypeLabel, useI18n } from "../lib/i18n";
import { formatDateTime } from "../lib/datetime";
import PageHeader from "../components/ui/PageHeader.vue";
import AppButton from "../components/ui/AppButton.vue";
import IconButton from "../components/ui/IconButton.vue";
import EmptyState from "../components/ui/EmptyState.vue";
import ErrorState from "../components/ui/ErrorState.vue";
import ListSkeleton from "../components/ui/ListSkeleton.vue";
import { confirmDialog } from "../lib/confirm";

type TrashMessage = PublicMessage & { deleted_at: string | null };

const { t } = useI18n();
const router = useRouter();
const items = ref<TrashMessage[]>([]);
const selectedIds = ref<number[]>([]);
const loading = ref(true);
const failed = ref(false);
const busy = ref<number | null>(null);
const batchBusy = ref(false);
const notice = ref("");

const allSelected = computed(
  () => items.value.length > 0 && selectedIds.value.length === items.value.length,
);
const canBatch = computed(() => selectedIds.value.length > 0 && !batchBusy.value);

function excerpt(item: TrashMessage): string {
  return item.text || item.caption || `[${contentTypeLabel(item.content_type)}]`;
}

function isSelected(id: number): boolean {
  return selectedIds.value.includes(id);
}

function toggle(id: number) {
  selectedIds.value = isSelected(id)
    ? selectedIds.value.filter((value) => value !== id)
    : [...selectedIds.value, id];
}

function toggleAll() {
  selectedIds.value = allSelected.value ? [] : items.value.map((item) => item.id);
}

async function load() {
  loading.value = true;
  failed.value = false;
  notice.value = "";
  try {
    items.value = (await api.listTrash(200)).items || [];
    selectedIds.value = [];
  } catch {
    failed.value = true;
    items.value = [];
  } finally {
    loading.value = false;
  }
}

async function restore(item: TrashMessage) {
  if (busy.value != null || batchBusy.value) return;
  busy.value = item.id;
  notice.value = "";
  try {
    await api.restoreMessage(item.id);
    items.value = items.value.filter((row) => row.id !== item.id);
    selectedIds.value = selectedIds.value.filter((id) => id !== item.id);
    notice.value = t("trash.restored");
  } catch (e: any) {
    notice.value = e?.message || t("common.failed");
  } finally {
    busy.value = null;
  }
}

async function purge(item: TrashMessage) {
  if (busy.value != null || batchBusy.value) return;
  const ok = await confirmDialog({ message: t("trash.purgeConfirm"), danger: true });
  if (!ok) return;
  busy.value = item.id;
  notice.value = "";
  try {
    await api.purgeMessage(item.id);
    items.value = items.value.filter((row) => row.id !== item.id);
    selectedIds.value = selectedIds.value.filter((id) => id !== item.id);
    notice.value = t("trash.purged");
  } catch (e: any) {
    notice.value = e?.message || t("common.failed");
  } finally {
    busy.value = null;
  }
}

async function restoreSelected() {
  if (!canBatch.value) return;
  const ids = [...selectedIds.value];
  batchBusy.value = true;
  notice.value = "";
  try {
    const results = await Promise.allSettled(ids.map((id) => api.restoreMessage(id)));
    const ok = ids.filter((_, index) => results[index].status === "fulfilled");
    const failedIds = ids.filter((_, index) => results[index].status === "rejected");
    items.value = items.value.filter((row) => !ok.includes(row.id));
    selectedIds.value = failedIds;
    notice.value = failedIds.length
      ? t("trash.batchPartial", { ok: ok.length, failed: failedIds.length })
      : t("trash.restoredCount", { count: ok.length });
  } catch (e: any) {
    notice.value = e?.message || t("common.failed");
  } finally {
    batchBusy.value = false;
  }
}

async function purgeSelected() {
  if (!canBatch.value) return;
  const ids = [...selectedIds.value];
  const ok = await confirmDialog({
    message: t("trash.purgeSelectedConfirm", { count: ids.length }),
    danger: true,
  });
  if (!ok) return;
  batchBusy.value = true;
  notice.value = "";
  try {
    const results = await Promise.allSettled(ids.map((id) => api.purgeMessage(id)));
    const ok = ids.filter((_, index) => results[index].status === "fulfilled");
    const failedIds = ids.filter((_, index) => results[index].status === "rejected");
    items.value = items.value.filter((row) => !ok.includes(row.id));
    selectedIds.value = failedIds;
    notice.value = failedIds.length
      ? t("trash.batchPartial", { ok: ok.length, failed: failedIds.length })
      : t("trash.purgedCount", { count: ok.length });
  } catch (e: any) {
    notice.value = e?.message || t("common.failed");
  } finally {
    batchBusy.value = false;
  }
}

onMounted(load);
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
        {{ t("trash.selected", { count: selectedIds.length, total: items.length }) }}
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
            :key="item.id"
            class="list-row state-layer cursor-pointer items-start gap-3 px-4 py-3"
            :class="{ 'is-selected': isSelected(item.id) }"
            @click="toggle(item.id)"
          >
            <input
              type="checkbox"
              class="mt-0.5 h-4 w-4 shrink-0 accent-accent"
              :checked="isSelected(item.id)"
              :aria-label="t('chat.selectMessage')"
              @click.stop
              @change="toggle(item.id)"
            />
            <div class="flex min-w-0 flex-1 flex-col gap-1 sm:flex-row sm:items-center">
              <div class="min-w-0 flex-1">
                <p class="line-clamp-2 whitespace-pre-wrap break-words text-body text-fg sm:line-clamp-1">
                  {{ excerpt(item) }}
                </p>
                <div class="mt-0.5 flex flex-wrap items-center gap-x-2 text-meta text-muted">
                  <span>{{ item.sender_name || t("chat.unknownSource") }}</span>
                  <span>· {{ item.deleted_at ? formatDateTime(item.deleted_at) : t("common.unknown") }}</span>
                  <span class="tabular-nums">#{{ item.id }}</span>
                </div>
              </div>
              <div class="flex shrink-0 flex-wrap items-center gap-1.5" @click.stop>
                <AppButton
                  size="sm"
                  :loading="busy === item.id"
                  :disabled="busy != null || batchBusy"
                  @click="restore(item)"
                >
                  {{ t("trash.restore") }}
                </AppButton>
                <AppButton
                  size="sm"
                  variant="danger"
                  :disabled="busy != null || batchBusy"
                  @click="purge(item)"
                >
                  {{ t("trash.purge") }}
                </AppButton>
              </div>
            </div>
          </article>
        </div>
      </div>
    </div>
  </div>
</template>