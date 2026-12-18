<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { api, type JobItem, type JobStats } from "../lib/api";
import { formatDateTime } from "../lib/datetime";
import { confirmDialog } from "../lib/confirm";
import { useI18n } from "../lib/i18n";
import PageHeader from "../components/ui/PageHeader.vue";
import AppButton from "../components/ui/AppButton.vue";
import IconButton from "../components/ui/IconButton.vue";
import EmptyState from "../components/ui/EmptyState.vue";
import ErrorState from "../components/ui/ErrorState.vue";
import ListSkeleton from "../components/ui/ListSkeleton.vue";
import AppIcon from "../components/ui/AppIcon.vue";
import { showToast } from "../lib/toast";

interface JobTypeStatView {
  type: string;
  count: number;
  avg_duration_ms: number | null;
}

type SortMode = "newest" | "failed_first";

const PAGE_SIZE = 50;
const statusOrder = ["pending", "running", "done", "failed", "cancelled"];
const sortOrder: SortMode[] = ["newest", "failed_first"];
const { t } = useI18n();
const jobs = ref<JobItem[]>([]);
const stats = ref<JobStats>({});
const total = ref(0);
const nextOffset = ref<number | null>(null);
const statusFilter = ref("all");
const typeFilter = ref("all");
const sortMode = ref<SortMode>("newest");
const loading = ref(true);
const failed = ref(false);
const refreshing = ref(false);
const loadingMore = ref(false);
const loadMoreFailed = ref(false);
const retryingId = ref<number | null>(null);
const stoppingId = ref<number | null>(null);
const batchRetrying = ref(false);
const selected = ref<Set<number>>(new Set());
const expandedErrors = ref<Set<number>>(new Set());
const batchNotice = ref<{ changed: number; skipped: number } | null>(null);
let timer: ReturnType<typeof setInterval> | null = null;
let pollCounter = 0;
let requestSeq = 0;

function tOr(key: string, fallback: string): string {
  const value = t(key);
  return value === key ? fallback : value;
}

function statusLabel(status: string): string {
  return tOr(`jobs.status.${status}`, status);
}

function typeLabel(type: string): string {
  return tOr(`jobs.type.${type}`, type);
}

const statusCounts = computed<Record<string, number>>(() => {
  const source = stats.value.by_status;
  if (source && typeof source === "object" && !Array.isArray(source)) return source;
  const counts: Record<string, number> = {};
  for (const status of statusOrder) {
    const value = stats.value[status];
    if (typeof value === "number") counts[status] = value;
  }
  return counts;
});

const statusItems = computed(() =>
  Object.entries(statusCounts.value)
    .filter(([, count]) => count > 0)
    .sort(([a], [b]) => {
      const ai = statusOrder.indexOf(a);
      const bi = statusOrder.indexOf(b);
      return (ai < 0 ? statusOrder.length : ai) - (bi < 0 ? statusOrder.length : bi);
    }),
);

const typeStats = computed<JobTypeStatView[]>(() => {
  const raw = stats.value.by_type;
  if (!raw) return [];
  if (Array.isArray(raw)) {
    return raw
      .map((entry, index) => {
        const item = entry as typeof entry & { type?: string };
        return {
          type: typeof item.type === "string" ? item.type : String(index),
          count: item.count ?? 0,
          avg_duration_ms: item.avg_duration_ms ?? null,
        };
      })
      .sort((a, b) => a.type.localeCompare(b.type));
  }
  return Object.entries(raw)
    .map(([type, entry]) => ({
      type,
      count: entry.count ?? 0,
      avg_duration_ms: entry.avg_duration_ms ?? null,
    }))
    .sort((a, b) => a.type.localeCompare(b.type));
});

const failedJobs = computed(() => jobs.value.filter((job) => job.status === "failed"));
const selectedCount = computed(() => selected.value.size);
const allFailedSelected = computed(
  () => failedJobs.value.length > 0 && failedJobs.value.every((job) => selected.value.has(job.id)),
);
const hasFilters = computed(() => statusFilter.value !== "all" || typeFilter.value !== "all");
const canBatchRetry = computed(() => selectedCount.value > 0 && !batchRetrying.value);

function buildQuery(offset: number, limit = PAGE_SIZE) {
  return {
    status: statusFilter.value === "all" ? undefined : statusFilter.value,
    type: typeFilter.value === "all" ? undefined : typeFilter.value,
    failed_first: sortMode.value === "failed_first",
    limit,
    offset,
  };
}

function pruneSelection() {
  const allowed = new Set(
    jobs.value.filter((job) => job.status === "failed").map((job) => job.id),
  );
  const next = new Set([...selected.value].filter((id) => allowed.has(id)));
  const changed =
    next.size !== selected.value.size || [...next].some((id) => !selected.value.has(id));
  if (changed) selected.value = next;
}

async function load(initial = false, preserve = false) {
  if (!initial && (loading.value || refreshing.value)) return;
  const seq = ++requestSeq;
  loadingMore.value = false;
  if (initial) loading.value = true;
  else refreshing.value = true;
  failed.value = false;
  try {
    const limit = preserve
      ? Math.min(200, Math.max(PAGE_SIZE, jobs.value.length))
      : PAGE_SIZE;
    const data = await api.getJobs(buildQuery(0, limit));
    if (seq !== requestSeq) return;
    jobs.value = data.items || [];
    stats.value = data.stats || {};
    total.value = data.total ?? jobs.value.length;
    nextOffset.value = data.next_offset ?? null;
    loadMoreFailed.value = false;
    pruneSelection();
  } catch {
    if (seq === requestSeq) failed.value = true;
  } finally {
    if (seq === requestSeq) {
      loading.value = false;
      refreshing.value = false;
    }
  }
}

async function loadMore() {
  if (loading.value || loadingMore.value || nextOffset.value == null) return;
  const seq = requestSeq;
  loadingMore.value = true;
  loadMoreFailed.value = false;
  try {
    const data = await api.getJobs(buildQuery(nextOffset.value, PAGE_SIZE));
    if (seq !== requestSeq) return;
    const seen = new Set(jobs.value.map((job) => job.id));
    jobs.value = [
      ...jobs.value,
      ...(data.items || []).filter((job) => !seen.has(job.id)),
    ];
    stats.value = data.stats || stats.value;
    total.value = data.total ?? total.value;
    nextOffset.value = data.next_offset ?? null;
    pruneSelection();
  } catch {
    if (seq === requestSeq) loadMoreFailed.value = true;
  } finally {
    if (seq === requestSeq) loadingMore.value = false;
  }
}

async function stopJob(id: number) {
  if (stoppingId.value != null) return;
  const ok = await confirmDialog({
    message: t("jobs.stopConfirm"),
    danger: true,
    confirmLabel: t("jobs.stop"),
  });
  if (!ok) return;
  stoppingId.value = id;
  try {
    await api.stopJob(id);
    await load(false, true);
  } catch (error: any) {
    showToast(error?.message || t("common.failed"), "error");
  } finally {
    stoppingId.value = null;
  }
}

async function retry(id: number) {
  if (retryingId.value != null) return;
  retryingId.value = id;
  try {
    await api.retryJob(id);
    await load(false, true);
  } catch (error: any) {
    showToast(error?.message || t("common.failed"), "error");
  } finally {
    retryingId.value = null;
  }
}

async function retrySelected() {
  if (!canBatchRetry.value) return;
  batchRetrying.value = true;
  batchNotice.value = null;
  try {
    const result = await api.retryJobs({ ids: [...selected.value] });
    batchNotice.value = {
      changed: result.changed ?? 0,
      skipped: result.skipped?.length ?? 0,
    };
    selected.value = new Set();
    await load(false, true);
  } catch (error: any) {
    showToast(error?.message || t("common.failed"), "error");
  } finally {
    batchRetrying.value = false;
  }
}

function toggleJob(id: number, checked: boolean) {
  const next = new Set(selected.value);
  if (checked) next.add(id);
  else next.delete(id);
  selected.value = next;
}

function toggleAllFailed(checked: boolean) {
  const next = new Set(selected.value);
  for (const job of failedJobs.value) {
    if (checked) next.add(job.id);
    else next.delete(job.id);
  }
  selected.value = next;
}

function onToggleJob(event: Event, id: number) {
  toggleJob(id, (event.target as HTMLInputElement).checked);
}

function onToggleAllFailed(event: Event) {
  toggleAllFailed((event.target as HTMLInputElement).checked);
}

function toggleStatus(status: string) {
  statusFilter.value = statusFilter.value === status ? "all" : status;
}

function toggleType(type: string) {
  typeFilter.value = typeFilter.value === type ? "all" : type;
}

function toggleError(id: number) {
  const next = new Set(expandedErrors.value);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  expandedErrors.value = next;
}

function isErrorExpanded(id: number) {
  return expandedErrors.value.has(id);
}

function clearFilters() {
  statusFilter.value = "all";
  typeFilter.value = "all";
}

function statusClass(status: string) {
  if (status === "done") return "text-success";
  if (status === "failed") return "text-danger";
  if (status === "running") return "text-warning";
  if (status === "cancelled") return "text-muted";
  return "text-muted";
}

function formatDuration(ms: number | null | undefined): string {
  if (ms == null || ms < 0) return "—";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  const seconds = ms / 1000;
  if (seconds < 60) return `${seconds.toFixed(seconds < 10 ? 1 : 0)} s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ${Math.round(seconds % 60)}s`;
  const hours = Math.floor(minutes / 60);
  return `${hours}h ${minutes % 60}m`;
}

function sortLabel(mode: SortMode): string {
  return mode === "failed_first"
    ? tOr("jobs.sortFailedFirst", "Failed first")
    : tOr("jobs.sortNewest", "Newest first");
}

watch([statusFilter, typeFilter, sortMode], () => {
  selected.value = new Set();
  expandedErrors.value = new Set();
  batchNotice.value = null;
  void load(true, false);
});

onMounted(() => {
  void load(true, false);
  timer = setInterval(() => {
    pollCounter += 1;
    if (document.hidden) return;
    const hasActive = jobs.value.some(
      (job) => job.status === "pending" || job.status === "running",
    );
    if (hasActive || pollCounter % 8 === 0) void load(false, true);
  }, 4000);
});

onBeforeUnmount(() => {
  if (timer) clearInterval(timer);
});
</script>

<template>
  <div class="flex h-full flex-col">
    <PageHeader :title="t('jobs.title')">
      <template #actions>
        <IconButton
          icon="refresh"
          :label="t('common.refresh')"
          :disabled="loading || refreshing"
          @click="load(false, true)"
        />
      </template>
    </PageHeader>

    <div class="min-h-0 flex-1 overflow-y-auto px-4 py-5 sm:px-6 sm:py-6">
      <div
        v-if="statusItems.length || typeStats.length"
        class="workspace-wide card mb-3 overflow-hidden !p-0"
        :aria-label="t('jobs.stats')"
      >
        <div class="flex flex-wrap items-center gap-x-2 gap-y-1.5 border-b border-line/60 px-3 py-2">
          <h2 class="text-body font-semibold text-fg">{{ t("jobs.overviewTitle") }}</h2>
          <span class="chip min-h-0 px-2.5 py-1 text-meta tabular-nums">
            {{ t("jobs.total", { total }) }}
          </span>
          <span v-if="refreshing" class="text-meta text-muted">{{ t("common.loading") }}</span>
          <div class="ml-auto flex flex-wrap items-center gap-2">
            <button
              v-if="hasFilters"
              type="button"
              class="px-1 text-meta text-muted transition-colors hover:text-fg hover:underline"
              @click="clearFilters"
            >
              {{ t("jobs.clearFilters") }}
            </button>
            <label for="jobs-sort" class="text-meta text-muted">{{ t("jobs.sort") }}</label>
            <select
              id="jobs-sort"
              v-model="sortMode"
              class="input !min-h-9 !w-auto min-w-[8.5rem] !rounded-full !bg-panel2/50 !py-1 text-meta"
            >
              <option v-for="mode in sortOrder" :key="mode" :value="mode">
                {{ sortLabel(mode) }}
              </option>
            </select>
          </div>
        </div>
        <div class="grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          <div v-if="statusItems.length" class="p-3">
            <p class="section-title mb-2">{{ t("jobs.statusSummary") }}</p>
            <div class="flex flex-wrap gap-1.5">
              <button
                v-for="[status, count] in statusItems"
                :key="status"
                type="button"
                class="inline-flex min-h-10 items-center gap-1.5 rounded-lg border px-2.5 text-meta transition-colors"
                :class="
                  statusFilter === status
                    ? 'border-accent/40 bg-accent/10 text-fg'
                    : 'border-line/70 bg-panel2/40 text-fg2 hover:border-accent/40 hover:bg-panel2'
                "
                :aria-pressed="statusFilter === status"
                @click="toggleStatus(status)"
              >
                <span class="h-1.5 w-1.5 rounded-full bg-current" :class="statusClass(status)" aria-hidden="true"></span>
                <span>{{ statusLabel(status) }}</span>
                <span class="font-semibold tabular-nums text-fg">{{ count }}</span>
              </button>
            </div>
          </div>
          <div
            v-if="typeStats.length"
            class="border-t border-line/60 p-3 lg:border-l lg:border-t-0"
          >
            <p class="section-title mb-2">{{ t("jobs.typeSummary") }}</p>
            <div class="flex flex-wrap gap-1.5">
              <button
                v-for="item in typeStats"
                :key="item.type"
                type="button"
                class="inline-flex min-h-10 items-center gap-1.5 rounded-lg border px-2.5 text-meta transition-colors"
                :class="
                  typeFilter === item.type
                    ? 'border-accent/40 bg-accent/10 text-fg'
                    : 'border-line/70 bg-panel2/40 text-fg2 hover:border-accent/40 hover:bg-panel2'
                "
                :aria-pressed="typeFilter === item.type"
                @click="toggleType(item.type)"
              >
                <span class="font-medium text-fg2">{{ typeLabel(item.type) }}</span>
                <span class="tabular-nums text-muted">{{ item.count }}</span>
                <span v-if="item.avg_duration_ms != null" class="text-caption text-muted">
                  · {{ t("jobs.average", { duration: formatDuration(item.avg_duration_ms) }) }}
                </span>
              </button>
            </div>
          </div>
        </div>
      </div>

      <div
        v-if="failedJobs.length"
        class="workspace-wide mb-3 flex flex-wrap items-center gap-2 rounded-xl border border-line bg-panel px-3 py-2"
      >
        <label class="inline-flex min-h-[44px] cursor-pointer items-center gap-2 text-body text-fg2">
          <input
            type="checkbox"
            class="h-4 w-4 accent-accent"
            :checked="allFailedSelected"
            :disabled="batchRetrying"
            @change="onToggleAllFailed"
          />
          {{ t("jobs.selectAllFailed") }}
        </label>
        <span v-if="selectedCount" class="text-meta text-muted">
          {{ t("jobs.selectedCount", { count: selectedCount }) }}
        </span>
        <AppButton
          variant="primary"
          size="sm"
          class="ml-auto !min-h-[44px]"
          :loading="batchRetrying"
          :disabled="!canBatchRetry"
          @click="retrySelected"
        >
          {{ t("jobs.retrySelected") }}
        </AppButton>
        <p v-if="batchNotice" class="w-full text-meta text-muted" role="status">
          {{
            t("jobs.batchResult", {
              changed: batchNotice.changed,
              skipped: batchNotice.skipped,
            })
          }}
        </p>
      </div>

      <ListSkeleton
        v-if="loading"
        variant="rows"
        :count="4"
        :label="t('common.loading')"
      />
      <ErrorState
        v-else-if="failed"
        :title="t('jobs.loadFailed')"
        :retry-label="t('common.retry')"
        @retry="load(true, false)"
      />
      <div v-else class="workspace-wide card overflow-hidden !p-0">
        <div class="hidden overflow-x-auto md:block">
          <table class="jobs-table data-table min-w-[920px]" :aria-label="t('jobs.title')">
            <thead>
              <tr>
                <th class="w-12">
                  <label class="inline-flex min-h-[44px] min-w-[44px] items-center justify-center">
                    <input
                      type="checkbox"
                      class="h-4 w-4 accent-accent"
                      :checked="allFailedSelected"
                      :disabled="!failedJobs.length || batchRetrying"
                      :aria-label="t('jobs.selectAllFailed')"
                      @change="onToggleAllFailed"
                    />
                  </label>
                </th>
                <th>#</th>
                <th>{{ t("jobs.type") }}</th>
                <th>{{ t("jobs.status") }}</th>
                <th>{{ t("jobs.attempts") }}</th>
                <th>{{ t("jobs.duration") }}</th>
                <th>{{ t("jobs.updatedAt") }}</th>
                <th>{{ t("jobs.error") }}</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="jobs.length === 0">
                <td colspan="9" class="p-0">
                  <EmptyState
                    icon="inbox"
                    :title="hasFilters ? t('jobs.emptyFiltered') : t('jobs.empty')"
                    :hint="hasFilters ? t('jobs.emptyFilteredHint') : ''"
                  >
                    <AppButton v-if="hasFilters" size="sm" @click="clearFilters">
                      {{ t("jobs.clearFilters") }}
                    </AppButton>
                  </EmptyState>
                </td>
              </tr>
              <tr v-for="job in jobs" :key="job.id" class="min-h-[44px]">
                <td>
                  <label
                    v-if="job.status === 'failed'"
                    class="inline-flex min-h-[44px] min-w-[44px] items-center justify-center"
                  >
                    <input
                      type="checkbox"
                      class="h-4 w-4 accent-accent"
                      :checked="selected.has(job.id)"
                      :disabled="batchRetrying"
                      :aria-label="t('jobs.selectJob', { id: job.id })"
                      @change="onToggleJob($event, job.id)"
                    />
                  </label>
                  <span v-else class="inline-block min-h-[44px] min-w-[44px]"></span>
                </td>
                <td class="tabular-nums text-muted">{{ job.id }}</td>
                <td class="whitespace-nowrap">
                  <span class="inline-flex min-h-[28px] items-center rounded-full border border-line bg-panel2 px-2 text-meta text-fg2">
                    {{ typeLabel(job.type) }}
                  </span>
                  <router-link
                    v-if="job.message_id"
                    :to="`/message/${job.message_id}`"
                    class="mt-0.5 block text-caption text-muted hover:text-accent"
                  >{{ t("jobs.messageRef", { id: job.message_id }) }}</router-link>
                </td>
                <td class="whitespace-nowrap text-meta" :class="statusClass(job.status)">
                  {{ statusLabel(job.status) }}
                  <span
                    v-if="job.status === 'pending' && job.queue_position"
                    class="ml-1 text-muted"
                    :title="t('jobs.queuePosition', { position: job.queue_position })"
                  >· #{{ job.queue_position }}</span>
                  <span
                    v-if="job.status === 'pending' && job.attempts > 0 && job.next_run_at"
                    class="mt-0.5 block text-caption font-normal text-muted"
                  >{{ t("jobs.retryAt", { time: formatDateTime(job.next_run_at) }) }}</span>
                </td>
                <td class="whitespace-nowrap tabular-nums">{{ job.attempts }}/{{ job.max_attempts }}</td>
                <td class="whitespace-nowrap tabular-nums text-meta text-muted">
                  {{ formatDuration(job.duration_ms) }}
                </td>
                <td class="whitespace-nowrap text-meta text-muted">
                  {{ job.updated_at ? formatDateTime(job.updated_at) : "—" }}
                </td>
                <td class="max-w-[18rem] align-top text-meta text-muted">
                  <button
                    v-if="job.last_error"
                    type="button"
                    class="block w-full text-left"
                    :title="job.last_error"
                    :aria-expanded="isErrorExpanded(job.id)"
                    @click="toggleError(job.id)"
                  >
                    <span
                      class="break-words"
                      :class="isErrorExpanded(job.id) ? 'whitespace-pre-wrap' : 'line-clamp-2'"
                    >
                      {{ job.last_error }}
                    </span>
                  </button>
                  <span v-else>—</span>
                </td>
                <td class="text-right">
                  <div class="flex flex-wrap justify-end gap-1.5">
                    <AppButton
                      v-if="job.status === 'pending'"
                      size="sm"
                      class="!min-h-[44px]"
                      :loading="retryingId === job.id"
                      :disabled="retryingId != null || stoppingId != null || batchRetrying"
                      @click="retry(job.id)"
                    >
                      {{ t("jobs.startNow") }}
                    </AppButton>
                    <AppButton
                      v-if="job.status === 'pending' || job.status === 'running'"
                      size="sm"
                      class="!min-h-[44px]"
                      :loading="stoppingId === job.id"
                      :disabled="stoppingId != null || batchRetrying"
                      @click="stopJob(job.id)"
                    >
                      {{ stoppingId === job.id ? t("jobs.stopping") : t("jobs.stop") }}
                    </AppButton>
                    <AppButton
                      v-if="job.status === 'failed' || job.status === 'cancelled'"
                      size="sm"
                      class="!min-h-[44px]"
                      :loading="retryingId === job.id"
                      :disabled="retryingId != null || stoppingId != null || batchRetrying"
                      @click="retry(job.id)"
                    >
                      {{ t("jobs.retry") }}
                    </AppButton>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="space-y-2 p-3 md:hidden">
          <EmptyState
            v-if="jobs.length === 0"
            icon="inbox"
            :title="hasFilters ? t('jobs.emptyFiltered') : t('jobs.empty')"
            :hint="hasFilters ? t('jobs.emptyFilteredHint') : ''"
          >
            <AppButton v-if="hasFilters" size="sm" @click="clearFilters">
              {{ t("jobs.clearFilters") }}
            </AppButton>
          </EmptyState>
          <article
            v-for="job in jobs"
            :key="job.id"
            class="rounded-xl border border-line bg-panel2/40 p-3"
          >
            <div class="flex items-start gap-2">
              <input
                v-if="job.status === 'failed'"
                type="checkbox"
                class="mt-2 h-4 w-4 accent-accent"
                :checked="selected.has(job.id)"
                :disabled="batchRetrying"
                :aria-label="t('jobs.selectJob', { id: job.id })"
                @change="onToggleJob($event, job.id)"
              />
              <div class="min-w-0 flex-1">
                <div class="flex flex-wrap items-center gap-2 text-meta">
                  <span class="chip min-h-0 px-2 py-0.5">{{ typeLabel(job.type) }}</span>
                  <span :class="statusClass(job.status)">{{ statusLabel(job.status) }}</span>
                  <span class="ml-auto text-muted">#{{ job.id }}</span>
                </div>
                <div class="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-meta text-muted">
                  <span>{{ job.attempts }}/{{ job.max_attempts }}</span>
                  <span>{{ formatDuration(job.duration_ms) }}</span>
                  <span>{{ formatDateTime(job.updated_at) }}</span>
                </div>
                <router-link
                  v-if="job.message_id"
                  :to="`/message/${job.message_id}`"
                  class="mt-1 inline-block text-meta text-accent"
                >{{ t("jobs.messageRef", { id: job.message_id }) }}</router-link>
                <p
                  v-if="job.status === 'pending' && job.attempts > 0 && job.next_run_at"
                  class="mt-1 text-meta text-warning"
                >{{ t("jobs.retryAt", { time: formatDateTime(job.next_run_at) }) }}</p>
                <button
                  v-if="job.last_error"
                  type="button"
                  class="mt-1 block w-full text-left text-meta text-muted"
                  :aria-expanded="isErrorExpanded(job.id)"
                  @click="toggleError(job.id)"
                >
                  <span :class="isErrorExpanded(job.id) ? 'whitespace-pre-wrap' : 'line-clamp-2'">
                    {{ job.last_error }}
                  </span>
                </button>
                <div class="mt-2 flex flex-wrap gap-1.5">
                  <AppButton
                    v-if="job.status === 'pending'"
                    size="sm"
                    class="!min-h-11"
                    :loading="retryingId === job.id"
                    :disabled="retryingId != null || stoppingId != null || batchRetrying"
                    @click="retry(job.id)"
                  >{{ t("jobs.startNow") }}</AppButton>
                  <AppButton
                    v-if="job.status === 'pending' || job.status === 'running'"
                    size="sm"
                    class="!min-h-11"
                    :loading="stoppingId === job.id"
                    :disabled="stoppingId != null || batchRetrying"
                    @click="stopJob(job.id)"
                  >{{ stoppingId === job.id ? t("jobs.stopping") : t("jobs.stop") }}</AppButton>
                  <AppButton
                    v-if="job.status === 'failed' || job.status === 'cancelled'"
                    size="sm"
                    class="!min-h-11"
                    :loading="retryingId === job.id"
                    :disabled="retryingId != null || stoppingId != null || batchRetrying"
                    @click="retry(job.id)"
                  >{{ t("jobs.retry") }}</AppButton>
                </div>
              </div>
            </div>
          </article>
        </div>
        <div
          v-if="nextOffset != null || loadMoreFailed"
          class="flex flex-col items-center gap-2 border-t border-line px-3 py-3"
        >
          <AppButton
            v-if="nextOffset != null"
            size="sm"
            class="!min-h-[44px]"
            :loading="loadingMore"
            @click="loadMore"
          >
            {{ loadingMore ? t("jobs.loadingMore") : t("jobs.loadMore") }}
          </AppButton>
          <p v-if="loadMoreFailed" class="text-meta text-danger">
            {{ t("jobs.loadMoreFailed") }}
          </p>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.jobs-table :deep(th),
.jobs-table :deep(td) {
  padding-top: 0.375rem;
  padding-bottom: 0.375rem;
}
</style>
