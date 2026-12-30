<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api, type Folder, type SourceChat, type Tag } from "../lib/api";
import { contentTypeLabel, useI18n } from "../lib/i18n";
import { loadSourceChats } from "../lib/chats";
import { formatDateTime } from "../lib/datetime";
import MessageDetail from "../components/MessageDetail.vue";
import SaveSearchDialog from "../components/SaveSearchDialog.vue";
import BulkActionBar from "../components/BulkActionBar.vue";
import { useSelectionStore } from "../stores/selection";
import { useSavedSearches } from "../composables/useSavedSearches";
import PageHeader from "../components/ui/PageHeader.vue";
import EmptyState from "../components/ui/EmptyState.vue";
import ErrorState from "../components/ui/ErrorState.vue";
import AppButton from "../components/ui/AppButton.vue";
import ListSkeleton from "../components/ui/ListSkeleton.vue";
import AppIcon from "../components/ui/AppIcon.vue";
import { useMediaQuery } from "../composables/useMediaQuery";
import { confirmDialog } from "../lib/confirm";

interface MsgEntity {
  type: string;
  offset: number;
  length: number;
  url?: string;
  language?: string;
  custom_emoji_id?: string;
  user_id?: number;
}

interface Msg {
  id: number;
  content_type: string;
  text: string | null;
  caption: string | null;
  date: string;
  sender_name: string | null;
  entities?: MsgEntity[];
  caption_entities?: MsgEntity[];
}

interface LocalSearchAttachment {
  id: number;
  file_name: string | null;
  mime: string | null;
  size_bytes: number | null;
  url: string;
  thumb_url: string | null;
}

interface LocalSearchMsg {
  kind: "local_message";
  id: number;
  thread_id: number;
  thread_title: string;
  origin: "local" | "collection";
  author: string | null;
  author_display_name: string | null;
  text: string | null;
  created_at: string | null;
  updated_at: string | null;
  date: string | null;
  attachment_count: number;
  attachments: LocalSearchAttachment[];
}

type SearchItem = (Msg & { kind?: "message" }) | LocalSearchMsg;
type SearchScope = "all" | "source" | "local";

interface HighlightPart {
  text: string;
  match: boolean;
}

interface SyntaxToken {
  raw: string;
  value: string;
  start: number;
  end: number;
  operator: string;
  arg: string;
  quoted: boolean;
  valid: boolean;
}

const { t } = useI18n();
const route = useRoute();
const router = useRouter();
const selection = useSelectionStore();
const q = ref("");
const scope = ref<SearchScope>("all");
const typeFilter = ref("all");
const items = ref<SearchItem[]>([]);
const loading = ref(false);
const loadingMore = ref(false);
const failed = ref(false);
const loadMoreFailed = ref(false);
const nextOffset = ref<number | null>(null);
const activeQuery = ref("");
const highlightQuery = ref("");
const syntaxWarnings = ref<string[]>([]);
const detailId = ref<number | null>(null);
const isWide = useMediaQuery("(min-width: 1280px)");
const chatFilter = ref<number | null>(null);
const saveOpen = ref(false);
const saveBusy = ref(false);
const saveError = ref("");
const editingSearchId = ref<number | null>(null);
const chatOptions = ref<SourceChat[]>([]);
const tags = ref<Tag[]>([]);
const folders = ref<Folder[]>([]);
const filterOpen = ref(false);
const dateFrom = ref("");
const dateTo = ref("");
const sender = ref("");
const tagId = ref<number | null>(null);
const folderId = ref<number | null>(null);
const hasMedia = ref<"" | "yes" | "no">("");
const { searches, isLoading: savedLoading, create: createSaved, update: updateSaved, remove: removeSaved } =
  useSavedSearches();


const typeOptions = [
  "all",
  "text",
  "photo",
  "video",
  "animation",
  "document",
  "audio",
  "voice",
  "sticker",
  "video_note",
];
const localTypeOptions = ["all", "text", "photo", "video", "document", "audio", "voice"];
const scopeOptions: { value: SearchScope; label: string }[] = [
  { value: "all", label: "search.scopeAll" },
  { value: "source", label: "search.scopeSource" },
  { value: "local", label: "search.scopeLocal" },
];
const availableTypeOptions = computed(() =>
  scope.value === "local" ? localTypeOptions : typeOptions,
);

function queryString(value: unknown): string {
  const raw = Array.isArray(value) ? value[0] : value;
  return typeof raw === "string" ? raw : "";
}

function queryInt(value: unknown): number | null {
  const raw = queryString(value);
  if (!raw) return null;
  const parsed = Number(raw);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null;
}

function applyRouteQuery(): void {
  const rawScope = queryString(route.query.scope);
  scope.value =
    rawScope === "source" || rawScope === "local" || rawScope === "all"
      ? rawScope
      : "all";
  const rawType = queryString(route.query.type);
  typeFilter.value = typeOptions.includes(rawType) ? rawType : "all";
  q.value = queryString(route.query.q);
  chatFilter.value = queryInt(route.query.chat_id);
  dateFrom.value = queryString(route.query.date_from);
  dateTo.value = queryString(route.query.date_to);
  sender.value = queryString(route.query.sender);
  tagId.value = queryInt(route.query.tag_id);
  folderId.value = queryInt(route.query.folder_id);
  const rawMedia = queryString(route.query.has_media);
  hasMedia.value = rawMedia === "yes" || rawMedia === "no" ? rawMedia : "";
}
applyRouteQuery();

function onScopeKeydown(event: KeyboardEvent, index: number) {
  if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
  event.preventDefault();
  let next = index;
  if (event.key === "ArrowRight") next = (index + 1) % scopeOptions.length;
  if (event.key === "ArrowLeft") {
    next = (index - 1 + scopeOptions.length) % scopeOptions.length;
  }
  if (event.key === "Home") next = 0;
  if (event.key === "End") next = scopeOptions.length - 1;
  scope.value = scopeOptions[next].value;
  const parent = (event.currentTarget as HTMLElement | null)?.parentElement;
  parent?.querySelectorAll<HTMLElement>('[role="radio"]')[next]?.focus();
}

function isLocalItem(item: SearchItem): item is LocalSearchMsg {
  return item.kind === "local_message";
}

function itemKey(item: SearchItem): string {
  return isLocalItem(item) ? `local:${item.id}` : `message:${item.id}`;
}

function sourceItems(): Msg[] {
  return items.value.filter((item): item is Msg & { kind?: "message" } => !isLocalItem(item));
}

function buildSearchScope(query: string) {
  const key = JSON.stringify([
    scope.value,
    query,
    typeFilter.value,
    chatFilter.value,
    dateFrom.value,
    dateTo.value,
    sender.value.trim(),
    tagId.value,
    folderId.value,
    hasMedia.value,
  ]);
  const labelParts = [
    t(
      scope.value === "local"
        ? "search.scopeLocal"
        : scope.value === "source"
          ? "search.scopeSource"
          : "search.scopeAll",
    ),
    query ? t("selection.sourceSearch", { query }) : t("selection.sourceSearchAll"),
  ];
  if (chatFilter.value != null && scope.value !== "local") {
    const chat = chatOptions.value.find((item) => item.tg_chat_id === chatFilter.value);
    labelParts.push(chat?.title || t("chat.sourceTitle", { id: chatFilter.value }));
  }
  if (tagId.value != null && scope.value !== "local") {
    const tag = tags.value.find((item) => item.id === tagId.value);
    if (tag) labelParts.push(tag.name);
  }
  if (folderId.value != null && scope.value !== "local") {
    const folder = folders.value.find((item) => item.id === folderId.value);
    if (folder) labelParts.push(folder.name);
  }
  return { key: `search:${key}`, label: labelParts.join(" · ") };
}
const appliedScope = ref(buildSearchScope(""));
watch(appliedScope, (scope) => selection.useScope(scope.key, scope.label), { immediate: true });

let timer: number | undefined;
let requestSeq = 0;

function typeLabel(value: string): string {
  if (value === "all") return t("search.typeAll");
  return t(`search.type_${value}`);
}

const syntaxOperators = new Set([
  "from",
  "type",
  "has",
  "before",
  "after",
  "tag",
  "folder",
  "chat",
]);
const syntaxContentTypes = new Set(typeOptions.filter((value) => value !== "all"));

function tokenizeQuery(value: string): SyntaxToken[] {
  const tokens: SyntaxToken[] = [];
  let index = 0;
  while (index < value.length) {
    if (/\s/.test(value[index])) {
      index += 1;
      continue;
    }
    const start = index;
    let tokenValue = "";
    let quote: string | null = null;
    while (index < value.length) {
      const char = value[index];
      if (quote) {
        if (char === "\\" && index + 1 < value.length) {
          index += 1;
          tokenValue += value[index];
          index += 1;
          continue;
        }
        if (char === quote) {
          quote = null;
          index += 1;
          continue;
        }
        tokenValue += char;
        index += 1;
        continue;
      }
      if (char === '"' || char === "'") {
        quote = char;
        index += 1;
        continue;
      }
      if (/\s/.test(char)) break;
      tokenValue += char;
      index += 1;
    }
    const quoted = value[start] === '"' || value[start] === "'";
    const separator = tokenValue.indexOf(":");
    const operator = separator > 0 ? tokenValue.slice(0, separator).toLowerCase() : "";
    const arg = separator > 0 ? tokenValue.slice(separator + 1) : "";
    const valid =
      !quoted &&
      separator > 0 &&
      arg.length > 0 &&
      syntaxOperators.has(operator) &&
      (operator !== "type" || syntaxContentTypes.has(arg.toLowerCase())) &&
      (operator !== "has" || arg.toLowerCase() === "media") &&
      ((operator !== "before" && operator !== "after") ||
        /^\d{4}-\d{2}-\d{2}$/.test(arg));
    tokens.push({
      raw: value.slice(start, index),
      value: tokenValue,
      start,
      end: index,
      operator,
      arg,
      quoted,
      valid,
    });
  }
  return tokens;
}

function freeTextFor(value: string): string {
  return tokenizeQuery(value)
    .filter((token) => !token.valid)
    .map((token) => token.value)
    .join(" ")
    .trim();
}

const syntaxFilters = computed(() => tokenizeQuery(q.value).filter((token) => token.valid));

function removeSyntaxToken(token: SyntaxToken) {
  let before = q.value.slice(0, token.start);
  let after = q.value.slice(token.end);
  if (before.endsWith(" ") && after.startsWith(" ")) after = after.slice(1);
  q.value = (before + after).trim();
}

const activeFilters = computed(() => {
  const items: { key: string; label: string; clear: () => void }[] = [];
  if (typeFilter.value !== "all") {
    items.push({
      key: "type",
      label: typeLabel(typeFilter.value),
      clear: () => (typeFilter.value = "all"),
    });
  }
  if (chatFilter.value != null && scope.value !== "local") {
    const chat = chatOptions.value.find((item) => item.tg_chat_id === chatFilter.value);
    items.push({
      key: "chat",
      label: chat?.title || t("search.chatFilter", { id: chatFilter.value }),
      clear: () => (chatFilter.value = null),
    });
  }
  if (dateFrom.value) {
    items.push({
      key: "dateFrom",
      label: `${t("search.dateFrom")}: ${dateFrom.value}`,
      clear: () => (dateFrom.value = ""),
    });
  }
  if (dateTo.value) {
    items.push({
      key: "dateTo",
      label: `${t("search.dateTo")}: ${dateTo.value}`,
      clear: () => (dateTo.value = ""),
    });
  }
  if (sender.value.trim()) {
    items.push({
      key: "sender",
      label: `${t(scope.value === "local" ? "search.author" : "search.sender")}: ${sender.value.trim()}`,
      clear: () => (sender.value = ""),
    });
  }
  if (tagId.value != null && scope.value !== "local") {
    const tag = tags.value.find((item) => item.id === tagId.value);
    items.push({
      key: "tag",
      label: tag?.name || t("search.tagFilter"),
      clear: () => (tagId.value = null),
    });
  }
  if (folderId.value != null && scope.value !== "local") {
    const folder = folders.value.find((item) => item.id === folderId.value);
    items.push({
      key: "folder",
      label: folder?.name || t("search.folderFilter"),
      clear: () => (folderId.value = null),
    });
  }
  if (hasMedia.value !== "") {
    items.push({
      key: "media",
      label: t(hasMedia.value === "yes" ? "search.withMedia" : "search.withoutMedia"),
      clear: () => (hasMedia.value = ""),
    });
  }
  return items;
});

function clearFilters() {
  typeFilter.value = "all";
  chatFilter.value = null;
  dateFrom.value = "";
  dateTo.value = "";
  sender.value = "";
  tagId.value = null;
  folderId.value = null;
  hasMedia.value = "";
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function highlightParts(text: string | null): HighlightPart[] {
  const value = text ?? "";
  const query = highlightQuery.value.trim();
  if (!value || !query) return [{ text: value, match: false }];

  const re = new RegExp(escapeRegExp(query), "gi");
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

function openDetail(id: number) {
  detailId.value = id;
}

function openLocalMessage(item: LocalSearchMsg) {
  void router.push({
    path: "/local",
    query: { thread: String(item.thread_id), message: String(item.id) },
  });
}

function openRow(item: SearchItem) {
  if (isLocalItem(item)) openLocalMessage(item);
  else openDetail(item.id);
}

function onRowClick(event: MouseEvent, item: SearchItem) {
  if ((event.target as HTMLElement | null)?.closest("a")) return;
  openRow(item);
}

function onDetailChanged() {
  if (activeQuery.value) void run(activeQuery.value, ++requestSeq, false);
}

function onDetailDeleted() {
  detailId.value = null;
  onDetailChanged();
}

function resetResults() {
  items.value = [];
  loading.value = false;
  loadingMore.value = false;
  failed.value = false;
  loadMoreFailed.value = false;
  nextOffset.value = null;
  activeQuery.value = "";
  highlightQuery.value = "";
  syntaxWarnings.value = [];
  appliedScope.value = buildSearchScope("");
}

function schedule(value: string) {
  window.clearTimeout(timer);
  const query = value.trim();
  const seq = ++requestSeq;

  if (!query) {
    resetResults();
    return;
  }

  loading.value = true;
  failed.value = false;
  loadMoreFailed.value = false;
  nextOffset.value = null;
  timer = window.setTimeout(() => void run(query, seq, false), 300);
}

async function run(query: string, seq: number, append: boolean) {
  const offset = append ? nextOffset.value ?? 0 : 0;
  const scope = buildSearchScope(query);
  try {
    const data = await api.search(query, {
      limit: 20,
      offset,
      scope: scope.value,
      type: typeFilter.value === "all" ? undefined : typeFilter.value,
      chatId: chatFilter.value ?? undefined,
      dateFrom: dateFrom.value || undefined,
      dateTo: dateTo.value || undefined,
      sender: sender.value.trim() || undefined,
      tagId: tagId.value ?? undefined,
      folderId: folderId.value ?? undefined,
      hasMedia: hasMedia.value === "yes" ? true : hasMedia.value === "no" ? false : undefined,
    });
    if (seq !== requestSeq) return;
    const incoming = data.items || [];
    items.value = append ? [...items.value, ...incoming] : incoming;
    activeQuery.value = query;
    highlightQuery.value = freeTextFor(query);
    syntaxWarnings.value = data.warnings || [];
    appliedScope.value = scope;
    nextOffset.value = data.next_offset ?? null;
    loadMoreFailed.value = false;
  } catch {
    if (seq !== requestSeq) return;
    if (append) {
      loadMoreFailed.value = true;
    } else {
      items.value = [];
      failed.value = true;
      syntaxWarnings.value = [];
      appliedScope.value = scope;
    }
  } finally {
    if (seq === requestSeq) {
      loading.value = false;
      loadingMore.value = false;
    }
  }
}

function applySavedSearch(saved: { query: string; filters: Record<string, unknown> }) {
  const filters = saved.filters || {};
  const savedScope = filters.scope;
  scope.value =
    savedScope === "source" || savedScope === "local" || savedScope === "all"
      ? savedScope
      : "all";
  typeFilter.value = typeof filters.type === "string" ? filters.type : "all";
  chatFilter.value = typeof filters.chat_id === "number" ? filters.chat_id : null;
  dateFrom.value = typeof filters.date_from === "string" ? filters.date_from : "";
  dateTo.value = typeof filters.date_to === "string" ? filters.date_to : "";
  sender.value = typeof filters.sender === "string" ? filters.sender : "";
  tagId.value = typeof filters.tag_id === "number" ? filters.tag_id : null;
  folderId.value = typeof filters.folder_id === "number" ? filters.folder_id : null;
  hasMedia.value = filters.has_media === true ? "yes" : filters.has_media === false ? "no" : "";
  q.value = saved.query;
}

function openNewSavedSearch() {
  editingSearchId.value = null;
  saveError.value = "";
  saveOpen.value = true;
}

function openEditSavedSearch(saved: { id: number }) {
  if (searches.value.find((item) => item.id === saved.id)) {
    applySavedSearch(searches.value.find((item) => item.id === saved.id)!);
  }
  editingSearchId.value = saved.id;
  saveError.value = "";
  saveOpen.value = true;
}

async function saveCurrentSearch(name: string) {
  saveBusy.value = true;
  saveError.value = "";
  const filters = {
    scope: scope.value,
    type: typeFilter.value === "all" ? undefined : typeFilter.value,
    chat_id: chatFilter.value ?? undefined,
    date_from: dateFrom.value || undefined,
    date_to: dateTo.value || undefined,
    sender: sender.value.trim() || undefined,
    tag_id: tagId.value ?? undefined,
    folder_id: folderId.value ?? undefined,
    has_media: hasMedia.value === "yes" ? true : hasMedia.value === "no" ? false : undefined,
  };
  try {
    if (editingSearchId.value != null) {
      await updateSaved.mutateAsync({
        id: editingSearchId.value,
        body: { name, query: q.value.trim(), filters },
      });
    } else {
      await createSaved.mutateAsync({ name, query: q.value.trim(), filters });
    }
    saveOpen.value = false;
    editingSearchId.value = null;
  } catch (e: any) {
    saveError.value = e?.message || t("search.saveFailed");
  } finally {
    saveBusy.value = false;
  }
}

async function deleteSavedSearch(id: number) {
  const ok = await confirmDialog({ message: t("search.savedDeleteConfirm"), danger: true });
  if (!ok) return;
  try {
    await removeSaved.mutateAsync(id);
  } catch (e: any) {
    failed.value = true;
  }
}

function refreshActive() {
  if (activeQuery.value) {
    void run(activeQuery.value, ++requestSeq, false);
  }
}

function retrySearch() {
  if (activeQuery.value) void run(activeQuery.value, ++requestSeq, false);
  else if (q.value.trim()) schedule(q.value);
}

function toggleBulk() {
  if (scope.value === "local") return;
  if (selection.active) selection.stop();
  else selection.start();
}

function loadMore() {
  if (loading.value || loadingMore.value || nextOffset.value == null) return;
  if (!activeQuery.value) return;
  loadingMore.value = true;
  loadMoreFailed.value = false;
  void run(activeQuery.value, ++requestSeq, true);
}

function buildRouteQuery(): Record<string, string> {
  const query: Record<string, string> = {};
  const keyword = q.value.trim();
  if (keyword) query.q = keyword;
  if (scope.value !== "all") query.scope = scope.value;
  if (typeFilter.value !== "all") query.type = typeFilter.value;
  if (chatFilter.value != null && scope.value !== "local") query.chat_id = String(chatFilter.value);
  if (dateFrom.value) query.date_from = dateFrom.value;
  if (dateTo.value) query.date_to = dateTo.value;
  if (sender.value.trim()) query.sender = sender.value.trim();
  if (tagId.value != null && scope.value !== "local") query.tag_id = String(tagId.value);
  if (folderId.value != null && scope.value !== "local") query.folder_id = String(folderId.value);
  if (hasMedia.value) query.has_media = hasMedia.value;
  return query;
}

function normalizedQueryKey(query: Record<string, unknown>): string {
  const params = new URLSearchParams();
  for (const key of Object.keys(query).sort()) {
    const value = query[key];
    const raw = Array.isArray(value) ? value[0] : value;
    if (typeof raw === "string" && raw !== "") params.set(key, raw);
  }
  return params.toString();
}

watch(
  [q, scope, typeFilter, chatFilter, dateFrom, dateTo, sender, tagId, folderId, hasMedia],
  () => {
    const next = buildRouteQuery();
    if (normalizedQueryKey(next) === normalizedQueryKey(route.query)) return;
    void router.replace({ query: next });
  },
  { flush: "post" },
);

watch(q, schedule);
watch(scope, (value) => {
  if (value === "local") {
    selection.stop();
    if (["animation", "sticker", "video_note"].includes(typeFilter.value)) {
      typeFilter.value = "all";
    }
  }
  schedule(q.value);
});
watch(typeFilter, () => schedule(q.value));
watch(chatFilter, () => schedule(q.value));
watch([dateFrom, dateTo, sender, tagId, folderId, hasMedia], () => schedule(q.value));
onMounted(async () => {
  try {
    chatOptions.value = await loadSourceChats();
  } catch {
    chatOptions.value = [];
  }
  try {
    const [tagData, folderData] = await Promise.all([api.listTags(), api.listFolders()]);
    tags.value = tagData.items || [];
    folders.value = folderData.items || [];
  } catch {
    tags.value = [];
    folders.value = [];
  }
  if (q.value.trim()) schedule(q.value);
});
onBeforeUnmount(() => window.clearTimeout(timer));
</script>

<template>
  <div class="flex h-full flex-col">
    <PageHeader :title="t('search.title')">
      <template #actions>
        <AppButton
          v-if="scope !== 'local'"
          size="sm"
          :variant="selection.active ? 'primary' : 'ghost'"
          @click="toggleBulk"
        >
          {{ selection.active ? t("chat.bulkCancel") : t("chat.bulk") }}
        </AppButton>
      </template>
    </PageHeader>

    <div class="flex min-h-0 flex-1">
      <div class="flex min-w-0 flex-1 flex-col">
    <div class="border-b border-line/50 bg-panel/70 backdrop-blur-xl">
      <div class="toolbar border-b-0">
        <div class="workspace-search flex flex-col gap-2 lg:flex-row lg:items-center">
          <input
            v-model="q"
            type="search"
            class="input !min-h-11 min-w-0 flex-1 !rounded-full !bg-panel2/50 px-4 text-heading"
            :placeholder="t('search.placeholder')"
            :aria-label="t('search.placeholder')"
          />
          <div class="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-center lg:flex-nowrap">
            <select
              v-model="typeFilter"
              class="input !min-h-10 min-w-0 !rounded-full !bg-panel2/50 sm:w-40"
              :aria-label="t('search.typeLabel')"
            >
              <option v-for="value in availableTypeOptions" :key="value" :value="value">
                {{ typeLabel(value) }}
              </option>
            </select>
            <select
              v-if="scope !== 'local'"
              v-model="chatFilter"
              class="input !min-h-10 min-w-0 !rounded-full !bg-panel2/50 sm:w-44"
              :aria-label="t('search.chatLabel')"
            >
              <option :value="null">{{ t("search.allChats") }}</option>
              <option v-for="chat in chatOptions" :key="chat.tg_chat_id" :value="chat.tg_chat_id">
                {{ chat.title }} ({{ chat.message_count }})
              </option>
            </select>
            <AppButton
              size="sm"
              class="!min-h-10 justify-center lg:shrink-0"
              :class="filterOpen || activeFilters.length ? 'border-accent/40 bg-accent/10 text-accent' : ''"
              :aria-expanded="filterOpen"
              aria-controls="search-advanced-filters"
              @click="filterOpen = !filterOpen"
            >
              <AppIcon name="filter" :size="14" />
              {{ filterOpen ? t("search.hideFilters") : t("search.showFilters") }}
              <span
                v-if="activeFilters.length"
                class="rounded-full bg-accent/15 px-1.5 text-caption tabular-nums text-accent"
              >{{ activeFilters.length }}</span>
            </AppButton>
            <AppButton
              size="sm"
              class="!min-h-10 justify-center lg:shrink-0"
              :disabled="!q.trim()"
              @click="openNewSavedSearch"
            >
              {{ t("search.save") }}
            </AppButton>
          </div>
        </div>
      </div>

      <div class="workspace-search px-3 pb-3 sm:px-4">
        <div
          class="mb-2 flex flex-wrap items-center gap-1.5"
          role="radiogroup"
          :aria-label="t('search.scopeLabel')"
        >
          <button
            v-for="(option, index) in scopeOptions"
            :key="option.value"
            type="button"
            role="radio"
            class="chip"
            :class="scope === option.value ? 'chip-active' : ''"
            :aria-checked="scope === option.value"
            :tabindex="scope === option.value ? 0 : -1"
            @click="scope = option.value"
            @keydown="onScopeKeydown($event, index)"
          >
            {{ t(option.label) }}
          </button>
          <span class="ml-1 hidden text-meta text-muted sm:inline">
            {{ t(`search.scopeHint_${scope}`) }}
          </span>
        </div>
        <p
          v-if="syntaxWarnings.length"
          class="mb-2 flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-1 text-meta text-warning"
          role="status"
        >
          <AppIcon name="alert" :size="13" />
          <span>{{ t("search.syntaxWarning") }}</span>
          <span class="min-w-0 break-words font-mono text-fg2">{{ syntaxWarnings.join(" · ") }}</span>
        </p>

        <Transition name="filter-reveal">
          <section
            v-if="filterOpen"
            id="search-advanced-filters"
            class="rounded-xl border border-line/60 bg-panel2/35 p-3"
            :aria-label="t('search.filtersPanel')"
          >
            <div class="mb-2.5 flex items-center justify-between gap-2">
              <h2 class="text-meta font-semibold text-fg2">{{ t("search.filtersPanel") }}</h2>
              <button
                v-if="activeFilters.length"
                type="button"
                class="text-meta text-muted transition-colors hover:text-fg hover:underline"
                @click="clearFilters"
              >
                {{ t("search.clearFilters") }}
              </button>
            </div>
            <div class="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              <div>
                <label class="label" for="search-date-from">{{ t("search.dateFrom") }}</label>
                <input id="search-date-from" v-model="dateFrom" type="date" class="input" :aria-label="t('search.dateFrom')" />
              </div>
              <div>
                <label class="label" for="search-date-to">{{ t("search.dateTo") }}</label>
                <input id="search-date-to" v-model="dateTo" type="date" class="input" :aria-label="t('search.dateTo')" />
              </div>
              <div>
                <label class="label" for="search-sender-filter">
                  {{ t(scope === "local" ? "search.author" : "search.sender") }}
                </label>
                <input
                  id="search-sender-filter"
                  v-model="sender"
                  class="input"
                  :placeholder="t(scope === 'local' ? 'search.authorPlaceholder' : 'search.senderPlaceholder')"
                  :aria-label="t(scope === 'local' ? 'search.author' : 'search.sender')"
                />
              </div>
              <div v-if="scope !== 'local'">
                <label class="label" for="search-tag-filter">{{ t("search.tagFilter") }}</label>
                <select id="search-tag-filter" v-model="tagId" class="input" :aria-label="t('search.tagFilter')">
                  <option :value="null">{{ t("search.all") }}</option>
                  <option v-for="tag in tags" :key="tag.id" :value="tag.id">{{ tag.name }}</option>
                </select>
              </div>
              <div v-if="scope !== 'local'">
                <label class="label" for="search-folder-filter">{{ t("search.folderFilter") }}</label>
                <select id="search-folder-filter" v-model="folderId" class="input" :aria-label="t('search.folderFilter')">
                  <option :value="null">{{ t("search.all") }}</option>
                  <option v-for="folder in folders" :key="folder.id" :value="folder.id">{{ folder.name }}</option>
                </select>
              </div>
              <div>
                <label class="label" for="search-media-filter">{{ t("search.mediaFilter") }}</label>
                <select id="search-media-filter" v-model="hasMedia" class="input" :aria-label="t('search.mediaFilter')">
                  <option value="">{{ t("search.all") }}</option>
                  <option value="yes">{{ t("search.withMedia") }}</option>
                  <option value="no">{{ t("search.withoutMedia") }}</option>
                </select>
              </div>
            </div>
            <p v-if="scope === 'local'" class="mt-2 text-meta text-muted">
              {{ t("search.localFilterHint") }}
            </p>
            <details class="mt-3 border-t border-line/50 pt-2 text-meta text-muted">
              <summary class="inline-flex cursor-pointer select-none items-center gap-1 hover:text-fg">
                <AppIcon name="info" :size="13" />
                <span>{{ t("search.hint") }}</span>
              </summary>
              <div class="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 rounded-lg border border-line bg-panel2 p-2 font-mono text-meta text-fg2">
                <span>from:&lt;sender&gt;</span>
                <span>type:&lt;text|photo|...&gt;</span>
                <span>has:media</span>
                <span>before:YYYY-MM-DD</span>
                <span>after:YYYY-MM-DD</span>
                <span>tag:&lt;name|id&gt;</span>
                <span>folder:&lt;name|id&gt;</span>
                <span>chat:&lt;id|@username|title&gt;</span>
                <span class="w-full font-sans text-muted">&quot;quoted value&quot;</span>
              </div>
            </details>
          </section>
        </Transition>

        <div
          v-if="activeFilters.length || syntaxFilters.length"
          class="mt-2 flex flex-wrap items-center gap-1.5"
        >
          <TransitionGroup tag="div" name="chip-pop" class="contents">
            <button
              v-for="filter in activeFilters"
              :key="filter.key"
              type="button"
              class="chip transition-[color,border-color,background-color] duration-150 hover:border-accent/40 hover:bg-panel hover:text-fg"
              :aria-label="`${filter.label} · ${t('common.delete')}`"
              @click="filter.clear()"
            >
              <span class="max-w-[12rem] truncate">{{ filter.label }}</span>
              <AppIcon name="close" :size="12" class="opacity-60" />
            </button>
          </TransitionGroup>
          <TransitionGroup tag="div" name="chip-pop" class="contents">
            <button
              v-for="token in syntaxFilters"
              :key="`${token.start}:${token.raw}`"
              type="button"
              class="chip transition-[color,border-color,background-color] duration-150 hover:border-accent/40 hover:bg-panel hover:text-fg"
              :aria-label="`${token.raw} · ${t('common.delete')}`"
              @click="removeSyntaxToken(token)"
            >
              <span class="max-w-[14rem] truncate font-mono">{{ token.raw }}</span>
              <AppIcon name="close" :size="12" class="opacity-60" />
            </button>
          </TransitionGroup>
          <button
            v-if="activeFilters.length"
            type="button"
            class="px-1 text-meta text-muted transition-colors hover:text-fg hover:underline"
            @click="clearFilters"
          >
            {{ t("search.clearFilters") }}
          </button>
        </div>

        <div v-if="searches.length || savedLoading" class="mt-2 flex flex-wrap items-center gap-1.5">
          <span class="mr-1 text-meta text-muted">{{ t("search.saved") }}</span>
          <span v-if="savedLoading" class="inline-flex gap-1.5" aria-hidden="true">
            <span
              v-for="index in 2"
              :key="index"
              class="h-7 w-20 animate-pulse rounded-full border border-line/50 bg-panel2/70"
            ></span>
          </span>
          <span
            v-for="saved in searches"
            :key="saved.id"
            class="inline-flex items-center overflow-hidden rounded-full border border-line bg-panel2 text-meta text-fg2 transition-[border-color,background-color] duration-150 hover:border-accent/30"
          >
            <button
              type="button"
              class="min-h-[28px] px-2.5 transition-colors duration-150 hover:bg-panel hover:text-fg active:bg-panel2/70"
              @click="applySavedSearch(saved)"
            >
              {{ saved.name }}
            </button>
            <button
              type="button"
              class="grid min-h-[28px] w-7 place-items-center border-l border-line text-muted transition-colors duration-150 hover:bg-panel hover:text-accent"
              :aria-label="t('search.savedEdit')"
              :title="t('search.savedEdit')"
              @click="openEditSavedSearch(saved)"
            >
              <AppIcon name="edit" :size="13" />
            </button>
            <button
              type="button"
              class="grid min-h-[28px] w-7 place-items-center border-l border-line text-muted transition-colors duration-150 hover:bg-danger/10 hover:text-danger"
              :aria-label="t('search.savedDelete')"
              :title="t('search.savedDelete')"
              @click="deleteSavedSearch(saved.id)"
            >
              <AppIcon name="close" :size="13" />
            </button>
          </span>
        </div>
      </div>
    </div>

    <BulkActionBar
      v-if="scope !== 'local'"
      @changed="refreshActive"
      @deleted="refreshActive"
      @select-all="selection.set(sourceItems().map((item) => item.id))"
    />

    <div class="flex-1 overflow-y-auto px-4 py-5 sm:px-6 sm:py-6">
      <div class="workspace-search">
        <ListSkeleton
          v-if="loading"
          variant="rows"
          :count="4"
          :label="t('common.loading')"
        />
        <ErrorState
          v-else-if="failed"
          :title="t('search.failed')"
          :retry-label="t('common.retry')"
          @retry="retrySearch"
        />
        <div v-else-if="!q.trim()" class="grid gap-3 py-2 lg:grid-cols-[1.15fr_1fr]">
          <section class="card p-6">
            <div class="grid h-12 w-12 place-items-center rounded-2xl border border-line/50 bg-panel2/70 text-muted">
              <AppIcon name="search" :size="21" />
            </div>
            <h2 class="mt-4 text-title font-semibold text-fg">{{ t("search.startTitle") }}</h2>
            <p class="mt-1 text-body text-muted">{{ t("search.idleHint") }}</p>
            <AppButton
              v-if="activeFilters.length"
              size="sm"
              class="mt-4"
              @click="clearFilters"
            >
              {{ t("search.clearFilters") }}
            </AppButton>
          </section>
          <section v-if="chatOptions.length" class="card overflow-hidden !p-3">
            <p class="section-title px-2 pb-1">{{ t("search.browseSources") }}</p>
            <router-link
              v-for="chat in chatOptions.slice(0, 8)"
              :key="chat.tg_chat_id"
              :to="`/chat/${chat.tg_chat_id}`"
              class="list-row min-h-[44px] rounded-xl"
            >
              <AppIcon name="inbox" :size="15" class="shrink-0 opacity-50" />
              <span class="min-w-0 flex-1 truncate">{{ chat.title }}</span>
              <span class="shrink-0 text-meta tabular-nums text-muted">{{ chat.message_count }}</span>
            </router-link>
          </section>
        </div>
        <EmptyState
          v-else-if="items.length === 0"
          icon="search"
          :title="t('search.empty')"
        >
          <AppButton v-if="activeFilters.length" size="sm" @click="clearFilters">
            {{ t("search.clearFilters") }}
          </AppButton>
        </EmptyState>
        <div v-else class="overflow-hidden rounded-2xl border border-line/60 bg-panel/80 shadow-depth-card">
          <article
            v-for="m in items"
            :key="itemKey(m)"
            role="button"
            tabindex="0"
            :aria-label="isLocalItem(m) ? t('search.openLocal') : t('search.openDetail')"
            class="list-row state-layer group min-h-[56px] cursor-pointer items-start px-4 py-3 focus-visible:bg-panel2/60 sm:items-center"
            :class="{
              'is-selected':
                !isLocalItem(m) && !selection.isStale && selection.ids.includes(m.id),
            }"
            @click="onRowClick($event, m)"
            @keydown.enter.self="openRow(m)"
            @keydown.space.self.prevent="openRow(m)"
          >
            <label
              v-if="selection.active && !isLocalItem(m)"
              class="flex shrink-0 items-center"
              @click.stop
            >
              <input
                type="checkbox"
                class="h-4 w-4 accent-accent"
                :checked="!selection.isStale && selection.ids.includes(m.id)"
                :aria-label="t('chat.selectMessage')"
                @change="selection.toggle(m.id)"
              />
            </label>
            <div class="flex min-w-0 flex-1 flex-col gap-0.5 sm:flex-row sm:items-center sm:gap-3">
              <div class="min-w-0 flex-1">
                <p
                  v-if="m.text"
                  class="line-clamp-2 whitespace-pre-wrap break-words text-body text-fg"
                >
                  <template v-for="(part, index) in highlightParts(m.text)" :key="index">
                    <mark v-if="part.match" class="rounded bg-accent/30 px-0.5 text-inherit">
                      {{ part.text }}
                    </mark>
                    <template v-else>{{ part.text }}</template>
                  </template>
                </p>
                <p
                  v-if="!isLocalItem(m) && m.caption"
                  class="line-clamp-1 whitespace-pre-wrap break-words text-meta text-fg2"
                >
                  <template v-for="(part, index) in highlightParts(m.caption)" :key="index">
                    <mark v-if="part.match" class="rounded bg-accent/30 px-0.5 text-inherit">
                      {{ part.text }}
                    </mark>
                    <template v-else>{{ part.text }}</template>
                  </template>
                </p>
                <p
                  v-if="!m.text && isLocalItem(m)"
                  class="text-meta text-muted"
                >
                  {{
                    m.attachment_count
                      ? t("search.localAttachments", { count: m.attachment_count })
                      : t("trash.emptyContent")
                  }}
                </p>
                <p
                  v-if="!m.text && !isLocalItem(m) && !m.caption"
                  class="text-meta text-muted"
                >
                  [{{ contentTypeLabel(m.content_type) }}]
                </p>
              </div>
              <div class="flex shrink-0 flex-wrap items-center gap-x-2 gap-y-1 text-meta text-muted">
                <template v-if="isLocalItem(m)">
                  <span class="chip min-h-0 px-1.5 py-0 text-caption text-accent">
                    {{ t("search.kindLocal") }}
                  </span>
                  <span
                    v-if="m.origin === 'collection'"
                    class="chip min-h-0 px-1.5 py-0 text-caption text-muted"
                  >
                    {{ t("collect.badge") }}
                  </span>
                  <span class="max-w-[12rem] truncate font-medium text-fg2">
                    {{ m.thread_title }}
                  </span>
                  <span class="max-w-[10rem] truncate">
                    {{ m.author_display_name || m.author || t("chat.unknownSource") }}
                  </span>
                  <span v-if="m.attachment_count && m.text">
                    {{ t("search.localAttachments", { count: m.attachment_count }) }}
                  </span>
                  <time class="tabular-nums">{{ formatDateTime(m.created_at) }}</time>
                </template>
                <template v-else>
                  <span class="max-w-[10rem] truncate">
                    {{ m.sender_name || t("chat.unknownSource") }}
                  </span>
                  <time class="tabular-nums">{{ formatDateTime(m.date) }}</time>
                </template>
              </div>
            </div>
            <AppIcon
              name="chevron-right"
              :size="14"
              class="ml-1 shrink-0 translate-x-0 text-muted opacity-60 transition-[opacity,transform] duration-150 sm:-translate-x-1 sm:opacity-0 sm:group-hover:translate-x-0 sm:group-hover:opacity-100 sm:group-focus-visible:translate-x-0 sm:group-focus-visible:opacity-100 motion-reduce:translate-x-0 motion-reduce:transition-none"
            />
          </article>
        </div>

        <div v-if="nextOffset != null" class="pb-4 pt-2 text-center">
          <AppButton
            size="sm"
            :loading="loadingMore"
            @click="loadMore"
          >
            {{ loadingMore ? t("search.loadingMore") : t("search.loadMore") }}
          </AppButton>
          <p v-if="loadMoreFailed" class="mt-2 text-meta text-danger">
            {{ t("search.loadMoreFailed") }}
          </p>
        </div>
      </div>
    </div>

      </div>

      <aside
        v-if="detailId !== null && isWide"
        class="hidden w-[20rem] shrink-0 xl:flex"
      >
        <MessageDetail
          :key="detailId ?? undefined"
          :message-id="detailId"
          variant="inspector"
          @close="detailId = null"
          @changed="onDetailChanged"
          @deleted="onDetailDeleted"
        />
      </aside>
    </div>

    <MessageDetail
      v-if="detailId !== null && !isWide"
      :key="detailId"
      :message-id="detailId"
      @close="detailId = null"
      @changed="onDetailChanged"
      @deleted="onDetailDeleted"
    />

    <SaveSearchDialog
      v-model:open="saveOpen"
      :default-name="editingSearchId != null ? searches.find((item) => item.id === editingSearchId)?.name || q.trim() : q.trim()"
      :busy="saveBusy"
      :error="saveError"
      @save="saveCurrentSearch"
    />
  </div>
</template>

<style scoped>
.chip-pop-enter-active,
.chip-pop-leave-active {
  transition: opacity 140ms ease, transform 140ms ease;
}
.chip-pop-enter-from,
.chip-pop-leave-to {
  opacity: 0;
  transform: scale(0.92);
}
.filter-reveal-enter-active,
.filter-reveal-leave-active {
  transition: opacity 140ms ease, transform 140ms ease;
}
.filter-reveal-enter-from,
.filter-reveal-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}
@media (prefers-reduced-motion: reduce) {
  .chip-pop-enter-active,
  .chip-pop-leave-active,
  .filter-reveal-enter-active,
  .filter-reveal-leave-active {
    transition: none;
  }
  .chip-pop-enter-from,
  .chip-pop-leave-to,
  .filter-reveal-enter-from,
  .filter-reveal-leave-to {
    transform: none;
  }
}
</style>