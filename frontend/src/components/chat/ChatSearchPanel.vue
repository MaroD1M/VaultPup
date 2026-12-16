<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { api } from "../../lib/api";
import { contentTypeLabel, useI18n } from "../../lib/i18n";
import { formatDateTime } from "../../lib/datetime";
import AppButton from "../ui/AppButton.vue";
import AppIcon from "../ui/AppIcon.vue";
import IconButton from "../ui/IconButton.vue";
import EmptyState from "../ui/EmptyState.vue";
import ErrorState from "../ui/ErrorState.vue";

interface SearchHit {
  id: number;
  tg_chat_id: number;
  content_type: string;
  text: string | null;
  caption: string | null;
  date: string | null;
  sender_name: string | null;
}

interface HighlightPart {
  text: string;
  match: boolean;
}

const props = withDefaults(
  defineProps<{
    chatId?: number | null;
    chatTitle?: string;
    showSource?: boolean;
    titles?: Map<number, string>;
  }>(),
  {
    chatId: null,
    chatTitle: "",
    showSource: false,
    titles: () => new Map<number, string>(),
  },
);

const emit = defineEmits<{
  (event: "select", id: number): void;
  (event: "close"): void;
}>();

const { t } = useI18n();
const query = ref("");
const activeQuery = ref("");
const results = ref<SearchHit[]>([]);
const loading = ref(false);
const failed = ref(false);
const searched = ref(false);
const activeIndex = ref(-1);
const inputRef = ref<HTMLInputElement | null>(null);
const listRef = ref<HTMLElement | null>(null);
let requestSeq = 0;

const scopeLabel = computed(() => {
  if (props.chatId == null) return t("search.allChats");
  return props.chatTitle || t("chat.sourceTitle", { id: props.chatId });
});

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function highlightParts(text: string | null): HighlightPart[] {
  const value = text ?? "";
  const needle = activeQuery.value.trim();
  if (!value || !needle) return [{ text: value, match: false }];

  const re = new RegExp(escapeRegExp(needle), "gi");
  const parts: HighlightPart[] = [];
  let last = 0;
  let match: RegExpExecArray | null;
  while ((match = re.exec(value)) !== null) {
    if (match[0].length === 0) {
      re.lastIndex += 1;
      continue;
    }
    if (match.index > last) {
      parts.push({ text: value.slice(last, match.index), match: false });
    }
    parts.push({ text: match[0], match: true });
    last = match.index + match[0].length;
  }
  if (last < value.length) parts.push({ text: value.slice(last), match: false });
  return parts.length ? parts : [{ text: value, match: false }];
}

function sourceTitle(id: number): string {
  return props.titles.get(id) || t("chat.sourceTitle", { id });
}

function scrollActiveIntoView() {
  const node = listRef.value?.querySelector<HTMLElement>(
    `[data-search-index="${activeIndex.value}"]`,
  );
  node?.scrollIntoView({ block: "nearest" });
}

function move(delta: number) {
  if (!results.value.length) return;
  const total = results.value.length;
  activeIndex.value = (activeIndex.value + delta + total) % total;
  void nextTick(scrollActiveIntoView);
}

function reset() {
  requestSeq += 1;
  query.value = "";
  activeQuery.value = "";
  results.value = [];
  loading.value = false;
  failed.value = false;
  searched.value = false;
  activeIndex.value = -1;
  void nextTick(() => inputRef.value?.focus());
}

async function run() {
  const text = query.value.trim();
  if (!text) {
    reset();
    return;
  }
  const seq = ++requestSeq;
  loading.value = true;
  failed.value = false;
  searched.value = true;
  results.value = [];
  activeIndex.value = -1;
  try {
    const data = await api.search(text, {
      limit: 50,
      chatId: props.chatId ?? undefined,
    });
    if (seq !== requestSeq) return;
    results.value = (data.items || []) as SearchHit[];
    activeQuery.value = text;
    activeIndex.value = results.value.length ? 0 : -1;
    await nextTick();
    scrollActiveIntoView();
  } catch {
    if (seq !== requestSeq) return;
    activeQuery.value = text;
    results.value = [];
    failed.value = true;
    activeIndex.value = -1;
  } finally {
    if (seq === requestSeq) loading.value = false;
  }
}

function open(hit: SearchHit) {
  emit("select", hit.id);
}

function onSubmit() {
  if (
    query.value.trim() === activeQuery.value &&
    results.value.length > 0
  ) {
    const hit = results.value[activeIndex.value];
    if (hit) open(hit);
    return;
  }
  void run();
}

function onKeydown(event: KeyboardEvent) {
  if (event.isComposing) return;
  if (event.key === "Escape") {
    event.preventDefault();
    emit("close");
    return;
  }
  if (event.target !== inputRef.value) return;
  if (event.key === "Enter") {
    event.preventDefault();
    onSubmit();
    return;
  }
  if (event.key === "ArrowDown") {
    event.preventDefault();
    move(1);
    return;
  }
  if (event.key === "ArrowUp") {
    event.preventDefault();
    move(-1);
  }
}

onMounted(() => {
  void nextTick(() => inputRef.value?.focus());
});

onBeforeUnmount(() => {
  requestSeq += 1;
});
</script>

<template>
  <section class="chat-search" role="search" @keydown="onKeydown">
    <div class="flex min-w-0 items-center gap-1.5">
      <div class="relative min-w-0 flex-1">
        <AppIcon
          name="search"
          :size="15"
          class="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted"
        />
        <input
          ref="inputRef"
          v-model="query"
          type="search"
          class="input h-10 !rounded-full !bg-panel2/50 py-1.5 pl-9 pr-8 text-body"
          :placeholder="t('search.placeholder')"
          :aria-label="t('search.title')"
          autocomplete="off"
        />
        <button
          v-if="query"
          type="button"
          class="absolute right-1.5 top-1/2 grid h-6 w-6 -translate-y-1/2 place-items-center rounded-md text-muted transition-colors hover:bg-panel2 hover:text-fg"
          :aria-label="t('common.close')"
          @click="reset"
        >
          <AppIcon name="close" :size="13" />
        </button>
      </div>
      <AppButton size="sm" variant="primary" :loading="loading" @click="run">
        {{ t("nav.search") }}
      </AppButton>
      <IconButton
        icon="close"
        :label="t('common.close')"
        :size="16"
        @click="$emit('close')"
      />
    </div>

    <div
      class="mt-1.5 flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-meta text-muted"
    >
      <span class="max-w-[12rem] truncate">{{ scopeLabel }}</span>
      <span
        v-if="searched && !loading && !failed"
        class="shrink-0 tabular-nums"
        aria-live="polite"
      >
        {{ results.length ? `${activeIndex + 1}/${results.length}` : 0 }}
      </span>
      <span class="truncate opacity-70">{{ t("palette.hint") }}</span>
      <div v-if="results.length" class="ml-auto flex items-center gap-1">
        <button
          type="button"
          class="search-step text-muted"
          :aria-label="t('chat.searchPrev')"
          @click="move(-1)"
        >
          <AppIcon name="chevron-right" :size="14" class="rotate-180" />
        </button>
        <button
          type="button"
          class="search-step text-muted"
          :aria-label="t('chat.searchNext')"
          @click="move(1)"
        >
          <AppIcon name="chevron-right" :size="14" />
        </button>
      </div>
    </div>

    <div
      v-if="loading"
      class="flex items-center gap-2 px-1 py-3 text-body text-muted"
      aria-live="polite"
    >
      <span
        class="h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent"
        aria-hidden="true"
      />
      {{ t("common.loading") }}
    </div>
    <ErrorState
      v-else-if="failed"
      :title="t('search.failed')"
      :retry-label="t('common.retry')"
      @retry="run"
    />
    <EmptyState
      v-else-if="searched && results.length === 0"
      icon="search"
      :title="t('search.empty')"
    />
    <div
      v-else-if="results.length"
      ref="listRef"
      class="chat-search-results mt-1.5 max-h-[min(46vh,28rem)] overflow-y-auto rounded-2xl border border-line/50 bg-panel/90 shadow-depth-card backdrop-blur-md"
    >
      <article
        v-for="(hit, index) in results"
        :key="hit.id"
        :data-search-index="index"
        role="button"
        tabindex="0"
        class="search-result group flex w-full cursor-pointer items-start gap-2.5 px-3.5 py-2.5 text-left"
        :class="{ 'is-active': index === activeIndex }"
        :aria-current="index === activeIndex ? 'true' : undefined"
        :aria-label="t('search.openDetail')"
        @click="open(hit)"
        @keydown.enter.stop.prevent="open(hit)"
        @keydown.space.stop.prevent="open(hit)"
        @mouseenter="activeIndex = index"
      >
        <span
          class="mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-full bg-panel2 text-muted"
        >
          <AppIcon name="messages" :size="13" />
        </span>
        <div class="min-w-0 flex-1">
          <p
            v-if="hit.text"
            class="line-clamp-2 whitespace-pre-wrap break-words text-body text-fg"
          >
            <template v-for="(part, partIndex) in highlightParts(hit.text)" :key="partIndex">
              <mark v-if="part.match" class="rounded bg-accent/30 px-0.5 text-inherit">
                {{ part.text }}
              </mark>
              <template v-else>{{ part.text }}</template>
            </template>
          </p>
          <p
            v-if="hit.caption"
            class="line-clamp-2 whitespace-pre-wrap break-words text-meta text-fg2"
          >
            <template v-for="(part, partIndex) in highlightParts(hit.caption)" :key="partIndex">
              <mark v-if="part.match" class="rounded bg-accent/30 px-0.5 text-inherit">
                {{ part.text }}
              </mark>
              <template v-else>{{ part.text }}</template>
            </template>
          </p>
          <p v-if="!hit.text && !hit.caption" class="text-meta text-muted">
            [{{ contentTypeLabel(hit.content_type) }}]
          </p>
          <div
            class="mt-1 flex min-w-0 items-center gap-x-2 text-meta text-muted"
          >
            <span class="truncate">
              {{ hit.sender_name || t("chat.unknownSource") }}
            </span>
            <span v-if="showSource" class="truncate">
              · {{ sourceTitle(hit.tg_chat_id) }}
            </span>
            <time v-if="hit.date" class="ml-auto shrink-0 tabular-nums">
              {{ formatDateTime(hit.date) }}
            </time>
          </div>
        </div>
        <AppIcon
          name="chevron-right"
          :size="14"
          class="mt-1 shrink-0 -translate-x-1 text-muted opacity-0 transition-[opacity,transform] duration-150 group-hover:translate-x-0 group-hover:opacity-100 group-focus-visible:translate-x-0 group-focus-visible:opacity-100 motion-reduce:translate-x-0 motion-reduce:transition-none"
        />
      </article>
    </div>
  </section>
</template>

<style scoped>
.chat-search {
  border-top: 1px solid rgb(var(--color-line) / 0.6);
  padding-top: 0.5rem;
}

.chat-search-results {
  scrollbar-gutter: stable;
}

.search-result {
  border-bottom: 1px solid rgb(var(--color-line) / 0.45);
  outline: none;
  transition:
    background-color var(--duration-fast) var(--ease-standard),
    box-shadow var(--duration-fast) var(--ease-standard);
}

.search-result:last-child {
  border-bottom: 0;
}

.search-result:hover,
.search-result.is-active {
  background-color: rgb(var(--color-panel2) / 0.75);
}

.search-result.is-active {
  box-shadow: inset 2px 0 0 rgb(var(--color-accent));
}

.search-result:focus-visible {
  outline: 2px solid rgb(var(--color-focus) / 0.55);
  outline-offset: -2px;
}

.search-step {
  display: grid;
  height: 1.75rem;
  width: 1.75rem;
  place-items: center;
  border: 1px solid rgb(var(--color-line));
  border-radius: 0.375rem;
  transition:
    background-color var(--duration-fast) var(--ease-standard),
    color var(--duration-fast) var(--ease-standard);
}

.search-step:hover {
  background-color: rgb(var(--color-panel2));
  color: rgb(var(--color-fg));
}

.search-step:focus-visible {
  outline: 2px solid rgb(var(--color-focus) / 0.55);
  outline-offset: 2px;
}
</style>
