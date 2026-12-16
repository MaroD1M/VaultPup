<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { api, type Overview, type OverviewRecentMessage } from "../lib/api";
import { formatDate, formatDateTime } from "../lib/datetime";
import { contentTypeLabel, useI18n } from "../lib/i18n";
import PageHeader from "../components/ui/PageHeader.vue";
import AppIcon from "../components/ui/AppIcon.vue";
import IconButton from "../components/ui/IconButton.vue";
import EmptyState from "../components/ui/EmptyState.vue";
import ErrorState from "../components/ui/ErrorState.vue";
import ListSkeleton from "../components/ui/ListSkeleton.vue";
import Avatar from "../components/Avatar.vue";

const { t, locale } = useI18n();
const data = ref<Overview | null>(null);
const loading = ref(true);
const failed = ref(false);

const cardLink =
  "group flex min-h-[44px] flex-col rounded-2xl border border-line/60 bg-panel/80 p-4 shadow-depth-card transition-colors hover:border-accent/35 hover:bg-panel2/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus focus-visible:ring-offset-2 focus-visible:ring-offset-bg motion-reduce:transition-none";

const statusCard =
  "block rounded-xl px-3.5 py-3.5 transition-colors hover:bg-panel2/55 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus motion-reduce:transition-none";

const totals = computed(() => data.value?.totals ?? { messages: 0, media: 0, sources: 0 });
const today = computed(() => data.value?.today ?? { messages: 0, media: 0 });
const storage = computed(
  () =>
    data.value?.storage ?? {
      db_bytes: 0,
      media_bytes: 0,
      media_files: 0,
      backups_bytes: 0,
      backups_count: 0,
      disk_total: null,
      disk_free: null,
    },
);
const access = computed(() => data.value?.access ?? { pending: 0, mode: "" });
const jobs = computed(
  () => data.value?.jobs ?? { pending: 0, running: 0, done: 0, failed: 0, total: 0 },
);
const bot = computed(
  () =>
    data.value?.bot ?? {
      configured: false,
      running: false,
      mode: "",
      download_limit_mb: null,
    },
);
const backup = computed(
  () => data.value?.backup ?? { last_success_at: null, last_error: null, count: 0, bytes: 0 },
);
const recent = computed(() => (data.value?.recent_messages ?? []).slice(0, 5));
const topSources = computed(() => (data.value?.top_sources ?? []).slice(0, 5));

const diskTotal = computed(() => {
  const value = storage.value.disk_total;
  return value != null && value > 0 ? value : null;
});
const diskFree = computed(() => {
  const value = storage.value.disk_free;
  if (value == null || diskTotal.value == null) return null;
  return Math.min(Math.max(value, 0), diskTotal.value);
});
const diskUsedPercent = computed(() => {
  if (diskTotal.value == null || diskFree.value == null) return null;
  return Math.min(
    100,
    Math.max(0, Math.round(((diskTotal.value - diskFree.value) / diskTotal.value) * 100)),
  );
});

const backupLast = computed(() => {
  const at = backup.value.last_success_at;
  const formatted = at ? formatDateTime(at) : "";
  return formatted
    ? t("settings.backupLastSuccess", { time: formatted })
    : t("settings.backupLastSuccessNever");
});

const botStatusKey = computed(() => {
  if (!bot.value.configured) return "overview.botNotConfigured";
  return bot.value.running ? "overview.botRunning" : "overview.botStopped";
});

const jobStats = computed(() => [
  { key: "pending", label: t("overview.jobsPending"), value: jobs.value.pending, class: "text-warning" },
  { key: "running", label: t("overview.jobsRunning"), value: jobs.value.running, class: "text-accent" },
  { key: "done", label: t("overview.jobsDone"), value: jobs.value.done, class: "text-success" },
  {
    key: "failed",
    label: t("overview.jobsFailed"),
    value: jobs.value.failed,
    class: jobs.value.failed > 0 ? "text-danger" : "text-muted",
  },
]);

function formatCount(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value) || value < 0) return "0";
  try {
    if (value < 10000) return new Intl.NumberFormat(locale.value).format(value);
    return new Intl.NumberFormat(locale.value, {
      notation: "compact",
      maximumFractionDigits: 1,
    }).format(value);
  } catch {
    return String(value);
  }
}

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

function accessModeLabel(mode: string): string {
  const value = (mode || "").toLowerCase();
  if (value === "personal") return t("access.modePersonal");
  if (value === "allowlist") return t("access.modeAllowlist");
  if (value === "open") return t("access.modeOpen");
  return mode || t("common.unknown");
}

function botModeLabel(mode: string): string {
  const value = (mode || "").toLowerCase();
  if (value === "local") return t("overview.botModeLocal");
  if (value === "official_fallback") return t("overview.botModeOfficial");
  if (value === "stopped") return t("overview.botModeStopped");
  return mode || t("common.unknown");
}

function messagePreview(message: OverviewRecentMessage): string {
  const body = (message.text || message.caption || "").replace(/\s+/g, " ").trim();
  if (body) return body;
  const type = (message.content_type || "").trim().toLowerCase();
  if (!type || type === "text") return t("overview.noContent");
  return contentTypeLabel(type);
}

async function load() {
  loading.value = true;
  failed.value = false;
  try {
    data.value = await api.getOverview();
  } catch {
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

onMounted(load);
</script>

<template>
  <div class="flex h-full min-w-0 flex-col">
    <PageHeader :title="t('overview.title')" :subtitle="t('overview.subtitle')">
      <template #actions>
        <IconButton
          icon="refresh"
          :label="t('common.refresh')"
          :disabled="loading"
          class="!min-h-[44px] !min-w-[44px]"
          @click="load"
        />
      </template>
    </PageHeader>

    <div class="min-h-0 flex-1 overflow-y-auto px-4 py-5 sm:px-8 sm:py-6">
      <div class="workspace-feed">
        <div v-if="loading" class="space-y-4">
          <div class="grid gap-3 sm:grid-cols-2">
            <div v-for="index in 2" :key="index" class="card">
              <div class="h-3.5 w-24 animate-pulse rounded bg-panel2 motion-reduce:animate-none"></div>
              <div class="mt-4 h-7 w-20 animate-pulse rounded bg-panel2 motion-reduce:animate-none"></div>
              <div class="mt-3 h-3 w-32 animate-pulse rounded bg-panel2 motion-reduce:animate-none"></div>
            </div>
          </div>
          <ListSkeleton variant="rows" :count="3" :label="t('common.loading')" />
        </div>

        <ErrorState
          v-else-if="failed && !data"
          :title="t('overview.loadFailed')"
          :retry-label="t('common.retry')"
          @retry="load"
        />

        <template v-else-if="data">
          <div
            v-if="failed"
            class="mb-4 flex flex-wrap items-center gap-2 rounded-lg border border-danger/25 bg-danger/10 px-3 py-2 text-meta text-danger"
            role="alert"
          >
            <AppIcon name="alert" :size="16" class="shrink-0" />
            <span class="min-w-0 flex-1">{{ t("overview.loadFailed") }}</span>
            <button type="button" class="btn-ghost min-h-[44px] px-2.5 text-meta" @click="load">
              {{ t("common.retry") }}
            </button>
          </div>

          <div class="grid min-w-0 gap-5 lg:grid-cols-[minmax(0,1fr)_21rem]">
            <div class="min-w-0 space-y-5">
              <div class="grid gap-3 sm:grid-cols-2">
                <router-link to="/messages" :class="cardLink">
                  <div class="flex items-center justify-between gap-2">
                    <h2 class="text-compact font-semibold text-fg">{{ t("overview.today") }}</h2>
                    <AppIcon name="chevron-right" :size="16" class="shrink-0 text-muted" />
                  </div>
                  <div class="mt-3 grid grid-cols-2 gap-3">
                    <div>
                      <p class="text-[28px] font-semibold leading-none tracking-[-0.03em] tabular-nums text-fg">
                        {{ formatCount(today.messages) }}
                      </p>
                      <p class="mt-0.5 text-meta text-muted">{{ t("overview.messages") }}</p>
                    </div>
                    <div>
                      <p class="text-[28px] font-semibold leading-none tracking-[-0.03em] tabular-nums text-fg">
                        {{ formatCount(today.media) }}
                      </p>
                      <p class="mt-0.5 text-meta text-muted">{{ t("overview.media") }}</p>
                    </div>
                  </div>
                </router-link>

                <router-link to="/messages" :class="cardLink">
                  <div class="flex items-center justify-between gap-2">
                    <h2 class="text-compact font-semibold text-fg">{{ t("overview.total") }}</h2>
                    <AppIcon name="chevron-right" :size="16" class="shrink-0 text-muted" />
                  </div>
                  <div class="mt-3 grid grid-cols-3 gap-2">
                    <div>
                      <p class="text-xl font-semibold tabular-nums text-fg">
                        {{ formatCount(totals.messages) }}
                      </p>
                      <p class="mt-0.5 text-meta text-muted">{{ t("overview.messages") }}</p>
                    </div>
                    <div>
                      <p class="text-xl font-semibold tabular-nums text-fg">
                        {{ formatCount(totals.media) }}
                      </p>
                      <p class="mt-0.5 text-meta text-muted">{{ t("overview.media") }}</p>
                    </div>
                    <div>
                      <p class="text-xl font-semibold tabular-nums text-fg">
                        {{ formatCount(totals.sources) }}
                      </p>
                      <p class="mt-0.5 text-meta text-muted">{{ t("overview.sources") }}</p>
                    </div>
                  </div>
                </router-link>
              </div>

              <article class="card min-w-0 overflow-hidden !p-0">
                <header class="flex min-w-0 items-center justify-between gap-2 border-b border-line/50 px-4 py-3.5 sm:px-5">
                  <h2 class="text-heading font-semibold tracking-[-0.01em] text-fg">{{ t("overview.recentMessages") }}</h2>
                  <router-link
                    to="/messages"
                    class="inline-flex min-h-[44px] items-center text-meta text-accent hover:underline"
                  >
                    {{ t("overview.viewAll") }}
                  </router-link>
                </header>
                <EmptyState
                  v-if="!recent.length"
                  icon="messages"
                  :title="t('overview.emptyRecent')"
                  :hint="t('overview.emptyRecentHint')"
                />
                <div v-else>
                  <router-link
                    v-for="message in recent"
                    :key="message.id"
                    :to="`/m/${message.id}`"
                    class="list-row min-h-[56px] min-w-0 items-start gap-3 px-4 py-3 sm:px-5"
                  >
                    <span
                      class="mt-0.5 grid h-9 w-9 shrink-0 place-items-center rounded-full bg-accent/10 text-accent"
                    >
                      <AppIcon name="messages" :size="16" />
                    </span>
                    <span class="min-w-0 flex-1">
                      <span class="flex min-w-0 items-baseline gap-2">
                        <span class="min-w-0 flex-1 truncate text-body font-medium text-fg">
                          {{ message.sender_name || t("common.unknown") }}
                        </span>
                        <time class="hidden shrink-0 text-caption tabular-nums text-muted sm:inline">
                          {{ formatDateTime(message.date) }}
                        </time>
                        <time class="shrink-0 text-caption tabular-nums text-muted sm:hidden">
                          {{ formatDate(message.date) }}
                        </time>
                      </span>
                      <span class="mt-0.5 block truncate text-meta text-muted">
                        {{ messagePreview(message) }}
                      </span>
                    </span>
                  </router-link>
                </div>
              </article>

              <article class="card min-w-0 overflow-hidden !p-0">
                <header class="min-w-0 border-b border-line/50 px-4 py-3.5 sm:px-5">
                  <h2 class="text-heading font-semibold tracking-[-0.01em] text-fg">{{ t("overview.topSources") }}</h2>
                </header>
                <EmptyState
                  v-if="!topSources.length"
                  icon="inbox"
                  :title="t('overview.emptySources')"
                  :hint="t('overview.emptySourcesHint')"
                />
                <div v-else>
                  <router-link
                    v-for="source in topSources"
                    :key="source.tg_chat_id"
                    :to="`/chat/${source.tg_chat_id}`"
                    class="list-row min-h-[58px] min-w-0 items-center gap-3 px-4 py-3 sm:px-5"
                  >
                    <Avatar kind="chat" :id="source.tg_chat_id" :name="source.title" :size="38" />
                    <span class="min-w-0 flex-1">
                      <span class="flex min-w-0 items-baseline gap-2">
                        <span class="min-w-0 flex-1 truncate text-body font-medium text-fg">
                          {{ source.title || t("common.unknown") }}
                        </span>
                        <span class="shrink-0 text-caption tabular-nums text-muted">
                          {{ formatDate(source.last_date) }}
                        </span>
                      </span>
                      <span class="mt-0.5 flex min-w-0 items-center gap-1.5 text-meta text-muted">
                        <span class="tabular-nums">
                          {{ t("overview.messageCount", { count: formatCount(source.message_count) }) }}
                        </span>
                        <span aria-hidden="true">·</span>
                        <span class="tabular-nums">
                          {{ t("overview.mediaCount", { count: formatCount(source.media_count) }) }}
                        </span>
                        <span class="ml-auto shrink-0 tabular-nums">
                          {{ formatBytes(source.media_bytes) }}
                        </span>
                      </span>
                    </span>
                  </router-link>
                </div>
              </article>
            </div>

            <div class="min-w-0 space-y-0 divide-y divide-line/40 rounded-2xl border border-line/60 bg-panel/70 p-2 shadow-depth-card">
              <router-link to="/settings" :class="statusCard">
                <div class="flex items-center justify-between gap-2">
                  <h2 class="text-compact font-semibold text-fg">{{ t("settings.storageTitle") }}</h2>
                  <AppIcon name="chevron-right" :size="16" class="shrink-0 text-muted" />
                </div>
                <dl class="mt-3 space-y-1.5 text-meta">
                  <div class="flex items-center justify-between gap-3 border-b border-line/70 pb-1.5">
                    <dt class="text-muted">{{ t("settings.storageDb") }}</dt>
                    <dd class="tabular-nums text-fg2">{{ formatBytes(storage.db_bytes) }}</dd>
                  </div>
                  <div class="flex items-center justify-between gap-3 border-b border-line/70 pb-1.5">
                    <dt class="text-muted">{{ t("settings.storageMedia") }}</dt>
                    <dd class="tabular-nums text-fg2">{{ formatBytes(storage.media_bytes) }}</dd>
                  </div>
                  <div class="flex items-center justify-between gap-3 border-b border-line/70 pb-1.5">
                    <dt class="text-muted">{{ t("settings.storageMediaCount") }}</dt>
                    <dd class="tabular-nums text-fg2">{{ formatCount(storage.media_files) }}</dd>
                  </div>
                  <div class="flex items-center justify-between gap-3">
                    <dt class="text-muted">{{ t("settings.storageBackups") }}</dt>
                    <dd class="tabular-nums text-fg2">
                      {{ formatBytes(storage.backups_bytes) }} ·
                      {{ formatCount(storage.backups_count) }}
                    </dd>
                  </div>
                </dl>
                <div v-if="diskTotal != null && diskFree != null && diskUsedPercent != null" class="mt-3">
                  <div class="flex items-center justify-between gap-3 text-meta">
                    <span class="text-muted">{{ t("settings.storageDisk") }}</span>
                    <span class="tabular-nums text-fg2">
                      {{
                        t("settings.diskUsage", {
                          free: formatBytes(diskFree),
                          total: formatBytes(diskTotal),
                        })
                      }}
                    </span>
                  </div>
                  <div
                    class="mt-1.5 h-1.5 overflow-hidden rounded-full bg-panel2"
                    role="progressbar"
                    :aria-label="t('settings.storageDisk')"
                    :aria-valuenow="diskUsedPercent"
                    aria-valuemin="0"
                    aria-valuemax="100"
                  >
                    <div
                      class="h-full rounded-full bg-accent transition-[width] duration-300 motion-reduce:transition-none"
                      :style="{ width: `${diskUsedPercent}%` }"
                    ></div>
                  </div>
                </div>
              </router-link>

              <router-link to="/settings" :class="statusCard">
                <div class="flex items-center justify-between gap-2">
                  <h2 class="text-compact font-semibold text-fg">{{ t("overview.botTitle") }}</h2>
                  <AppIcon name="chevron-right" :size="16" class="shrink-0 text-muted" />
                </div>
                <div class="mt-3 flex flex-wrap items-center gap-1.5">
                  <span class="chip px-2 py-0.5 text-meta" :class="bot.running ? 'chip-active' : ''">
                    <span
                      class="h-1.5 w-1.5 rounded-full"
                      :class="
                        bot.configured ? (bot.running ? 'bg-success' : 'bg-warning') : 'bg-muted'
                      "
                      aria-hidden="true"
                    ></span>
                    {{ t(botStatusKey) }}
                  </span>
                  <span v-if="bot.mode" class="chip px-2 py-0.5 text-meta">
                    {{ botModeLabel(bot.mode) }}
                  </span>
                </div>
                <p v-if="bot.configured" class="mt-2 text-meta text-muted">
                  {{
                    t("overview.botDownloadLimit", {
                      value:
                        bot.download_limit_mb != null
                          ? `${formatCount(bot.download_limit_mb)} MB`
                          : t("common.unset"),
                    })
                  }}
                </p>
              </router-link>

              <router-link to="/access" :class="statusCard">
                <div class="flex items-center justify-between gap-2">
                  <h2 class="text-compact font-semibold text-fg">{{ t("nav.access") }}</h2>
                  <AppIcon name="chevron-right" :size="16" class="shrink-0 text-muted" />
                </div>
                <div class="mt-3 flex items-end justify-between gap-3">
                  <div>
                    <p
                      class="text-2xl font-semibold tabular-nums"
                      :class="access.pending > 0 ? 'text-warning' : 'text-fg'"
                    >
                      {{ formatCount(access.pending) }}
                    </p>
                    <p class="mt-0.5 text-meta text-muted">
                      {{ t("overview.pendingApprovals") }}
                    </p>
                  </div>
                  <span class="chip px-2 py-0.5 text-meta">{{ accessModeLabel(access.mode) }}</span>
                </div>
              </router-link>

              <router-link to="/jobs" :class="statusCard">
                <div class="flex items-center justify-between gap-2">
                  <h2 class="text-compact font-semibold text-fg">{{ t("nav.jobs") }}</h2>
                  <span class="text-meta tabular-nums text-muted">
                    {{ t("overview.jobsTotal", { count: formatCount(jobs.total) }) }}
                  </span>
                </div>
                <div class="mt-3 grid grid-cols-4 gap-2">
                  <div v-for="stat in jobStats" :key="stat.key" class="min-w-0 text-center">
                    <p class="text-lg font-semibold tabular-nums" :class="stat.class">
                      {{ formatCount(stat.value) }}
                    </p>
                    <p class="truncate text-caption text-muted">{{ stat.label }}</p>
                  </div>
                </div>
              </router-link>

              <router-link to="/settings" :class="statusCard">
                <div class="flex items-center justify-between gap-2">
                  <h2 class="text-compact font-semibold text-fg">{{ t("overview.backupTitle") }}</h2>
                  <AppIcon name="chevron-right" :size="16" class="shrink-0 text-muted" />
                </div>
                <p class="mt-2 text-meta text-muted">{{ backupLast }}</p>
                <p
                  v-if="backup.last_error"
                  class="mt-1 truncate text-meta text-danger"
                  :title="backup.last_error"
                >
                  {{ t("settings.backupLastError", { error: backup.last_error }) }}
                </p>
                <div class="mt-3 grid grid-cols-2 gap-3">
                  <div>
                    <p class="text-meta text-muted">{{ t("overview.backupCount") }}</p>
                    <p class="mt-0.5 text-lg font-semibold tabular-nums text-fg">
                      {{ formatCount(backup.count) }}
                    </p>
                  </div>
                  <div>
                    <p class="text-meta text-muted">{{ t("settings.backupSize") }}</p>
                    <p class="mt-0.5 text-lg font-semibold tabular-nums text-fg">
                      {{ formatBytes(backup.bytes) }}
                    </p>
                  </div>
                </div>
              </router-link>
            </div>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>
