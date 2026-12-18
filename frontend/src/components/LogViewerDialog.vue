<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import {
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogOverlay,
  DialogPortal,
  DialogRoot,
  DialogTitle,
} from "reka-ui";
import { api, type LogsResult } from "../lib/api";
import { useI18n } from "../lib/i18n";

const props = defineProps<{ open: boolean; source: string; title: string }>();
const emit = defineEmits<{ (e: "update:open", value: boolean): void }>();
const { t } = useI18n();
const content = ref("");
const result = ref<LogsResult | null>(null);
const loading = ref(false);
const downloading = ref(false);
const failed = ref("");
const keyword = ref("");
const level = ref("");
const lineCount = ref(200);
const autoRefresh = ref(false);
const lineOptions = [200, 500, 1000, 2000];
const levelOptions = computed(() => [
  { value: "", label: t("logs.levelAll") },
  { value: "info", label: t("logs.levelInfo") },
  { value: "warning", label: t("logs.levelWarning") },
  { value: "error", label: t("logs.levelError") },
]);
const summary = computed(() => {
  const data = result.value;
  if (!data) return "";
  return t("logs.resultSummary", {
    matched: data.matched,
    returned: data.returned,
  });
});

let refreshTimer: ReturnType<typeof setInterval> | null = null;
let searchTimer: ReturnType<typeof setTimeout> | null = null;
let requestSeq = 0;

async function load(silent = false) {
  const seq = ++requestSeq;
  if (!silent) loading.value = true;
  failed.value = "";
  try {
    const data = await api.getLogs({
      source: props.source,
      lines: lineCount.value,
      keyword: keyword.value.trim(),
      level: level.value,
    });
    if (seq !== requestSeq) return;
    result.value = data;
    content.value = data.content || "";
  } catch (e: any) {
    if (seq !== requestSeq) return;
    failed.value = e?.message || t("common.failed");
    content.value = "";
    result.value = null;
  } finally {
    if (seq === requestSeq) loading.value = false;
  }
}

function stopAutoRefresh() {
  if (refreshTimer !== null) {
    clearInterval(refreshTimer);
    refreshTimer = null;
  }
}

function startAutoRefresh() {
  stopAutoRefresh();
  if (!props.open || !autoRefresh.value) return;
  refreshTimer = window.setInterval(() => {
    if (document.hidden) return;
    void load(true);
  }, 5000);
}

function onVisibilityChange() {
  if (document.hidden) {
    stopAutoRefresh();
    return;
  }
  if (props.open && autoRefresh.value) {
    void load(true);
    startAutoRefresh();
  }
}

async function download() {
  downloading.value = true;
  failed.value = "";
  try {
    const blob = await api.downloadLogs({
      source: props.source,
      lines: lineCount.value,
      keyword: keyword.value.trim(),
      level: level.value,
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `vaultpup-${props.source}-logs.txt`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  } catch (e: any) {
    failed.value = e?.message || t("common.failed");
  } finally {
    downloading.value = false;
  }
}

watch(
  () => [props.open, props.source] as const,
  ([open]) => {
    if (open) {
      void load();
      startAutoRefresh();
    } else {
      stopAutoRefresh();
    }
  },
  { immediate: true },
);

watch(autoRefresh, () => {
  if (autoRefresh.value) startAutoRefresh();
  else stopAutoRefresh();
});

watch(keyword, () => {
  if (searchTimer !== null) clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    if (props.open) void load();
  }, 300);
});

watch([level, lineCount], () => {
  if (props.open) void load();
});

onMounted(() => {
  document.addEventListener("visibilitychange", onVisibilityChange);
});

onBeforeUnmount(() => {
  document.removeEventListener("visibilitychange", onVisibilityChange);
  stopAutoRefresh();
  if (searchTimer !== null) clearTimeout(searchTimer);
});
</script>

<template>
  <DialogRoot :open="open" @update:open="emit('update:open', $event)">
    <DialogPortal>
      <DialogOverlay class="fixed inset-0 z-[80] bg-black/60" />
      <DialogContent
        class="log-dialog fixed inset-0 z-[81] flex h-[100dvh] w-full flex-col bg-panel p-4 outline-none sm:left-1/2 sm:top-1/2 sm:h-[80vh] sm:w-[calc(100%-2rem)] sm:max-w-4xl sm:-translate-x-1/2 sm:-translate-y-1/2 sm:rounded-2xl sm:border sm:border-line/60 sm:shadow-depth-overlay"
      >
        <div class="flex items-start justify-between gap-3">
          <div class="min-w-0">
            <DialogTitle class="truncate text-body font-semibold">{{ title }}</DialogTitle>
            <DialogDescription class="mt-1 text-meta text-muted">
              {{ t("logs.subtitle") }}
            </DialogDescription>
          </div>
          <DialogClose as-child>
            <button type="button" class="btn-ghost log-action shrink-0 px-3 py-1 text-meta">
              {{ t("common.close") }}
            </button>
          </DialogClose>
        </div>

        <div class="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-[minmax(0,1fr)_9rem_7rem_auto]">
          <input
            v-model="keyword"
            type="search"
            class="input log-field"
            :placeholder="t('logs.keywordPlaceholder')"
            :aria-label="t('logs.keyword')"
          />
          <select v-model="level" class="input log-field" :aria-label="t('logs.level')">
            <option v-for="option in levelOptions" :key="option.value" :value="option.value">
              {{ option.label }}
            </option>
          </select>
          <select v-model.number="lineCount" class="input log-field" :aria-label="t('logs.lineCount')">
            <option v-for="option in lineOptions" :key="option" :value="option">{{ option }}</option>
          </select>
          <div class="flex flex-wrap items-center gap-2">
            <label class="log-toggle flex min-h-control-lg items-center gap-2 px-1 text-meta text-fg2">
              <input v-model="autoRefresh" type="checkbox" class="h-4 w-4 accent-accent" />
              <span>{{ t("logs.autoRefresh") }}</span>
            </label>
            <button
              type="button"
              class="btn-ghost log-action px-3 py-1 text-meta"
              :disabled="loading || downloading"
              @click="load()"
            >
              {{ loading ? t("common.loading") : t("common.refresh") }}
            </button>
            <button
              type="button"
              class="btn-ghost log-action px-3 py-1 text-meta"
              :disabled="downloading"
              @click="download"
            >
              {{ downloading ? t("common.loading") : t("logs.download") }}
            </button>
          </div>
        </div>

        <div class="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-meta text-muted" aria-live="polite">
          <span v-if="summary">{{ summary }}</span>
          <span v-if="result?.truncated" class="text-warning">{{ t("logs.truncated") }}</span>
        </div>

        <p v-if="failed" class="mt-2 text-meta text-danger" role="alert">{{ failed }}</p>
        <div
          v-if="loading && !content"
          class="mt-3 flex min-h-0 flex-1 items-center justify-center rounded-lg bg-bg p-3 text-meta text-muted"
          aria-busy="true"
        >
          {{ t("common.loading") }}
        </div>
        <div
          v-else-if="!content && !failed"
          class="mt-3 flex min-h-0 flex-1 items-center justify-center rounded-lg bg-bg p-3 text-meta text-muted"
        >
          {{ t("logs.empty") }}
        </div>
        <pre
          v-if="content"
          class="mt-3 min-h-0 flex-1 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-bg p-3 text-meta text-fg2"
        >{{ content }}</pre>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>

<style scoped>
@media (max-width: 639.98px) {
  .log-dialog {
    padding-top: max(1rem, var(--safe-top));
    padding-right: max(1rem, var(--safe-right));
    padding-bottom: max(1rem, var(--safe-bottom));
    padding-left: max(1rem, var(--safe-left));
  }
}

@media (max-width: 767.98px) {
  .log-action,
  .log-field,
  .log-toggle {
    min-height: 44px;
  }
  .log-action {
    min-width: 44px;
  }
}
</style>
