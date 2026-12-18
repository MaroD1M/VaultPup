<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api, type PublicMessage, type SourceChat } from "../lib/api";
import { useAppearance } from "../lib/appearance";
import { invalidateSourceChats, loadSourceChats, useSourceChats } from "../lib/chats";
import { useI18n } from "../lib/i18n";
import MessageCard from "../components/MessageCard.vue";
import MessageDetail from "../components/MessageDetail.vue";
import MessageLocalReplies from "../components/MessageLocalReplies.vue";
import Avatar from "../components/Avatar.vue";
import ChatDateDivider from "../components/chat/ChatDateDivider.vue";
import ChatInfoRail from "../components/chat/ChatInfoRail.vue";
import { isSameMessageDay, messageDayLabel } from "../components/chat/chatGroups";
import {
  countByFilter,
  mediaPreviewSource,
  messageMatchesFilter,
  type ChatFilter,
  type ChatMediaPreview,
} from "../components/chat/chatFilters";
import BulkActionBar from "../components/BulkActionBar.vue";
import { useSelectionStore } from "../stores/selection";
import { localRepliesCache, localRepliesLoaded } from "../lib/local-replies";
import PageHeader from "../components/ui/PageHeader.vue";
import AppButton from "../components/ui/AppButton.vue";
import IconButton from "../components/ui/IconButton.vue";
import EmptyState from "../components/ui/EmptyState.vue";
import ErrorState from "../components/ui/ErrorState.vue";
import ListSkeleton from "../components/ui/ListSkeleton.vue";
import ChatSearchPanel from "../components/chat/ChatSearchPanel.vue";
import ChatMediaGallery from "../components/chat/ChatMediaGallery.vue";
import { DynamicScroller, DynamicScrollerItem } from "vue-virtual-scroller";
import { useMediaQuery } from "../composables/useMediaQuery";
import "vue-virtual-scroller/dist/vue-virtual-scroller.css";

type Msg = PublicMessage;

const { t } = useI18n();
const { density } = useAppearance();
const route = useRoute();
const router = useRouter();
const PAGE_SIZE = 50;

const chatId = computed<number | null>(() => {
  const raw = route.params.id;
  const value = Number(Array.isArray(raw) ? raw[0] : raw);
  return Number.isInteger(value) && value !== 0 ? value : null;
});
const threadId = computed<number | null>(() => {
  const raw = route.query.thread;
  const value = Number(Array.isArray(raw) ? raw[0] : raw);
  return Number.isInteger(value) && value > 0 ? value : null;
});
const isChat = computed(() => route.name === "chat" || chatId.value != null);
const chatTitle = ref<string | null>(null);
const chatTitles = ref<Map<number, string>>(new Map());
const chatSources = ref<Map<number, SourceChat>>(new Map());
const { chats: sourceChatList } = useSourceChats();
const replyNotice = ref("");
const locallyRemovedIds = ref<Set<number>>(new Set());
let replyNoticeTimer: number | undefined;
const title = computed(() => {
  const base =
    chatTitle.value ||
    (chatId.value != null
      ? t("chat.sourceTitle", { id: chatId.value })
      : t("chat.title"));
  return threadId.value != null
    ? `${base} · ${t("chat.topicThread", { id: threadId.value })}`
    : base;
});
const headerAvatarName = computed(() =>
  chatId.value != null
    ? chatTitle.value || t("chat.sourceTitle", { id: chatId.value })
    : "",
);
const chatSource = computed<SourceChat | null>(() =>
  chatId.value != null ? chatSources.value.get(chatId.value) ?? null : null,
);

function syncChatTitle() {
  chatTitle.value =
    chatId.value != null ? chatTitles.value.get(chatId.value) ?? null : null;
}

let chatTitleSignature = "";

function syncChatSources(items: SourceChat[]) {
  const nextTitles = new Map<number, string>();
  const nextSources = new Map<number, SourceChat>();
  for (const chat of items) {
    nextTitles.set(chat.tg_chat_id, chat.title);
    nextSources.set(chat.tg_chat_id, chat);
  }
  const signature = [...nextTitles.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([id, title]) => `${id}:${title}`)
    .join("|");
  const titlesChanged = signature !== chatTitleSignature;
  chatTitleSignature = signature;
  chatTitles.value = nextTitles;
  chatSources.value = nextSources;
  syncChatTitle();
  if (titlesChanged && messages.value.length) {
    messages.value = messages.value.map((item) => ({ ...item }));
  }
}

async function loadChatTitles() {
  try {
    syncChatSources(await loadSourceChats());
  } catch {
    chatTitles.value = new Map();
    chatSources.value = new Map();
    syncChatTitle();
  }
}

watch(sourceChatList, (items) => syncChatSources(items));

function sourceTitleFor(message: Msg): string {
  return (
    chatTitles.value.get(message.tg_chat_id) ||
    t("chat.sourceTitle", { id: message.tg_chat_id })
  );
}

function sourceKindLabel(type: string): string {
  const value = (type || "").toLowerCase();
  if (value === "private" || value === "user") return t("chat.kindUser");
  if (value === "channel") return t("chat.kindChannel");
  if (value === "group" || value === "supergroup" || value === "chat") {
    return t("chat.kindGroup");
  }
  return "";
}

const messages = ref<Msg[]>([]);
const freshIds = ref<Set<number>>(new Set());
const localReplies = localRepliesCache;
const localReplyLoaded = localRepliesLoaded;
const replyComposerId = ref<number | null>(null);

function openLocalReply(id: number) {
  if (localReplies[id] === undefined) localReplies[id] = [];
  localReplyLoaded.add(id);
  replyComposerId.value = id;
}
let replyLoadTimer: ReturnType<typeof setTimeout> | null = null;

async function loadLocalRepliesForVisible() {
  const ids = messages.value
    .map((message) => message.id)
    .filter((id) => !localReplyLoaded.has(id));
  if (!ids.length) return;
  ids.forEach((id) => localReplyLoaded.add(id));
  try {
    const result = await api.listLocalRepliesBatch(ids);
    for (const id of ids) localReplies[id] = [];
    for (const reply of result.items) {
      (localReplies[reply.message_id] ??= []).push(reply);
    }
  } catch {
    ids.forEach((id) => localReplyLoaded.delete(id));
  }
}

watch(
  () => messages.value.map((message) => message.id).join(","),
  () => {
    if (replyLoadTimer) clearTimeout(replyLoadTimer);
    replyLoadTimer = setTimeout(() => {
      replyLoadTimer = null;
      void loadLocalRepliesForVisible();
    }, 120);
  },
);
const freshTimers = new Map<number, number>();
const loading = ref(true);
const loadingMore = ref(false);
const loadFailed = ref(false);
const loadMoreFailed = ref(false);
const nextCursor = ref<number | null>(null);
const detailId = ref<number | null>(null);
const detailAutoEdit = ref(false);

function openDetail(id: number) {
  detailAutoEdit.value = false;
  detailId.value = id;
}

function openEdit(id: number) {
  detailAutoEdit.value = true;
  detailId.value = id;
}

async function onMessageUpdated(id: number) {
  try {
    const data = await api.getMessage(id);
    const index = messages.value.findIndex((message) => message.id === id);
    if (index < 0) return;
    messages.value[index] = {
      ...messages.value[index],
      text: data.text,
      caption: data.caption,
      entities: data.entities,
      caption_entities: data.caption_entities,
      local_edited_at: data.local_edited_at,
      local_edited_by: data.local_edited_by,
      has_original: data.has_original,
    };
  } catch {
    void refresh();
  }
}

function closeDetail() {
  detailId.value = null;
  detailAutoEdit.value = false;
}
const searchOpen = ref(false);
const searchTrigger = ref<{ focus: () => void } | null>(null);
const railOpen = ref(true);
const galleryOpen = ref(false);
const activeFilter = ref<ChatFilter>("all");
const isWide = useMediaQuery("(min-width: 1280px)");
const isUltraWide = useMediaQuery("(min-width: 1440px)");
const scrollerRef = ref<any>(null);
const selection = useSelectionStore();
const chatScope = computed(() => ({
  key: `chat:${chatId.value ?? "all"}:thread:${threadId.value ?? "none"}`,
  label: title.value,
}));

const headerSubtitle = computed(() => {
  if (!isChat.value || chatId.value == null) return "";
  const parts: string[] = [];
  if (chatSource.value?.message_count != null) {
    parts.push(t("chat.messagesCount", { count: chatSource.value.message_count }));
  }
  if (chatSource.value?.type) {
    const kind = sourceKindLabel(chatSource.value.type);
    if (kind) parts.push(kind);
  }
  if (chatSource.value?.username) parts.push(`@${chatSource.value.username}`);
  if (!parts.length && messages.value.length) {
    parts.push(t("chat.loadedCount", { count: messages.value.length }));
  }
  return parts.join(" · ");
});

const filterCounts = computed(() => countByFilter(messages.value));
const visibleMessages = computed(() => {
  if (!isChat.value || activeFilter.value === "all") return messages.value;
  return messages.value.filter((message) =>
    messageMatchesFilter(message, activeFilter.value),
  );
});
const recentMedia = computed<ChatMediaPreview[]>(() => {
  const items: ChatMediaPreview[] = [];
  for (const message of messages.value) {
    for (const media of message.media ?? []) {
      items.push({
        key: `${message.id}:${media.id}`,
        messageId: message.id,
        src: mediaPreviewSource(media),
        kind: media.kind,
        hasSpoiler: media.has_spoiler,
      });
      if (items.length >= 9) return items;
    }
  }
  return items;
});
const showInfoRail = computed(
  () =>
    isChat.value &&
    isUltraWide.value &&
    railOpen.value &&
    detailId.value === null,
);

function sameGroup(left: Msg, right: Msg): boolean {
  return (
    left.tg_chat_id === right.tg_chat_id &&
    (left.sender_name || "") === (right.sender_name || "") &&
    (left.forward_name || "") === (right.forward_name || "") &&
    (left.forward_kind || "") === (right.forward_kind || "") &&
    isSameMessageDay(left.date, right.date)
  );
}

function previousVisibleMessage(index: number): Msg | undefined {
  for (let i = index - 1; i >= 0; i -= 1) {
    const candidate = visibleMessages.value[i];
    if (!locallyRemovedIds.value.has(candidate.id)) return candidate;
  }
  return undefined;
}

function nextVisibleMessage(index: number): Msg | undefined {
  for (let i = index + 1; i < visibleMessages.value.length; i += 1) {
    const candidate = visibleMessages.value[i];
    if (!locallyRemovedIds.value.has(candidate.id)) return candidate;
  }
  return undefined;
}

function isGroupStart(message: Msg, index: number): boolean {
  const previous = previousVisibleMessage(index);
  return !previous || !sameGroup(previous, message);
}

function isGroupEnd(message: Msg, index: number): boolean {
  const next = nextVisibleMessage(index);
  return !next || !sameGroup(message, next);
}

function isDayStart(message: Msg, index: number): boolean {
  const previous = previousVisibleMessage(index);
  return !previous || !isSameMessageDay(previous.date, message.date);
}

watch(chatScope, (scope) => selection.useScope(scope.key, scope.label), { immediate: true });
function toggleBulkMode() {
  if (selection.active) {
    selection.stop();
  } else {
    if (searchOpen.value) closeSearch(false);
    selection.start();
  }
}

function openSearch() {
  if (selection.active) selection.stop();
  if (searchOpen.value) {
    closeSearch(false);
    void nextTick(() => {
      searchOpen.value = true;
    });
    return;
  }
  searchOpen.value = true;
}

function toggleSearch() {
  if (searchOpen.value) {
    closeSearch();
    return;
  }
  openSearch();
}

function closeSearch(restoreFocus = true) {
  if (!searchOpen.value) return;
  searchOpen.value = false;
  if (restoreFocus) {
    void nextTick(() => {
      const active = document.activeElement;
      if (!active || active === document.body) searchTrigger.value?.focus();
    });
  }
}

async function consumeSearchShortcut() {
  if (route.query.search !== "1") return;
  const query = { ...route.query };
  delete query.search;
  await router.replace({ query });
  openSearch();
}

function onChatSearchShortcut() {
  openSearch();
}

function openSearchResult(id: number) {
  searchOpen.value = false;
  openDetail(id);
}

function openGalleryMessage(id: number) {
  galleryOpen.value = false;
  openDetail(id);
}
let atBottom = true;
let pageSeq = 0;

async function fetchPage(cursor?: number | null) {
  return api.messages(PAGE_SIZE, cursor ?? null, chatId.value, threadId.value);
}

async function onReply(payload: { chatId: number; tgId: number }) {
  try {
    const found = await api.lookupMessage(payload.chatId, payload.tgId);
    openDetail(found.id);
  } catch {
    window.clearTimeout(replyNoticeTimer);
    replyNotice.value = t("chat.replyMissing");
    replyNoticeTimer = window.setTimeout(() => (replyNotice.value = ""), 3000);
  }
}

function onTopic(payload: { chatId: number; threadId: number }) {
  void router.push({
    name: "chat",
    params: { id: payload.chatId },
    query: { thread: String(payload.threadId) },
  });
}

function clearTopic() {
  if (chatId.value == null) return;
  void router.push({ name: "chat", params: { id: chatId.value }, query: {} });
}

let scrollToLatestToken = 0;

function scrollToLatest() {
  atBottom = true;
  const token = ++scrollToLatestToken;
  let frames = 0;
  const pin = () => {
    if (token !== scrollToLatestToken) return;
    const el = document.querySelector<HTMLElement>(".chat-stage .chat-scroller");
    if (el) el.scrollTop = el.scrollHeight;
    frames += 1;
    if (frames < 30) window.requestAnimationFrame(pin);
  };
  void nextTick(pin);
}

async function refresh(expectedSeq?: unknown) {
  const seq = typeof expectedSeq === "number" ? expectedSeq : pageSeq;
  const wasAtBottom = atBottom;
  try {
    const data = await fetchPage();
    if (seq !== pageSeq) return;
    messages.value = [...(data.items || [])].reverse();
    locallyRemovedIds.value = new Set();
    nextCursor.value = data.next_cursor ?? null;
    loadMoreFailed.value = false;
    loadFailed.value = false;
    if (wasAtBottom) scrollToLatest();
  } catch {
    if (seq === pageSeq && !messages.value.length) loadFailed.value = true;
  }
}

async function load() {
  const seq = pageSeq;
  loading.value = true;
  loadFailed.value = false;
  try {
    await refresh(seq);
  } finally {
    if (seq === pageSeq) {
      loading.value = false;
      if (atBottom) scrollToLatest();
    }
  }
}

async function loadMore() {
  if (loading.value || loadingMore.value || nextCursor.value == null) return;
  const seq = pageSeq;
  loadingMore.value = true;
  loadMoreFailed.value = false;
  try {
    const data = await fetchPage(nextCursor.value);
    if (seq !== pageSeq) return;
    const seen = new Set(messages.value.map((m) => m.id));
    const older = [...(data.items || [])]
      .reverse()
      .filter((item) => !seen.has(item.id));
    if (older.length) messages.value = [...older, ...messages.value];
    nextCursor.value = data.next_cursor ?? null;
    scheduleScrollerResize();
  } catch {
    if (seq === pageSeq) loadMoreFailed.value = true;
  } finally {
    if (seq === pageSeq) loadingMore.value = false;
  }
}

function markFresh(ids: number[]) {
  if (!ids.length) return;
  const next = new Set(freshIds.value);
  for (const id of ids) {
    next.add(id);
    window.clearTimeout(freshTimers.get(id));
    freshTimers.set(
      id,
      window.setTimeout(() => {
        const current = new Set(freshIds.value);
        current.delete(id);
        freshIds.value = current;
        freshTimers.delete(id);
      }, 1600),
    );
  }
  freshIds.value = next;
}

function clearFresh() {
  for (const timer of freshTimers.values()) window.clearTimeout(timer);
  freshTimers.clear();
  freshIds.value = new Set();
}

function onScroll(event: Event) {
  const el = event.currentTarget as HTMLElement;
  atBottom = el.scrollHeight - el.scrollTop - el.clientHeight <= 64;
  if (el.scrollTop <= 240 && nextCursor.value != null && !loadingMore.value) {
    void loadMore();
  }
}

function onDeleted() {
  closeDetail();
  invalidateSourceChats();
  void refresh();
}

function onCardDeleted(id: number) {
  if (selection.ids.includes(id)) selection.toggle(id);
  if (detailId.value === id) closeDetail();
  const next = new Set(locallyRemovedIds.value);
  next.add(id);
  locallyRemovedIds.value = next;
  messages.value = messages.value.map((item) => (item.id === id ? item : { ...item }));
  invalidateSourceChats();
  scheduleScrollerResize();
}

function onCardRestored(id: number) {
  if (!locallyRemovedIds.value.has(id)) return;
  const next = new Set(locallyRemovedIds.value);
  next.delete(id);
  locallyRemovedIds.value = next;
  messages.value = messages.value.map((item) => (item.id === id ? item : { ...item }));
  invalidateSourceChats();
  scheduleScrollerResize();
}

function onCardUpdated(id: number) {
  if (detailId.value === id) void refresh();
  invalidateSourceChats();
  void onMessageUpdated(id).then(scheduleScrollerResize);
}

function scheduleScrollerResize() {
  void nextTick(() => {
    scrollerRef.value?.forceUpdate();
    window.requestAnimationFrame(() => scrollerRef.value?.forceUpdate());
  });
}

function onMessageResized() {
  scheduleScrollerResize();
}

function onBulkChanged() {
  invalidateSourceChats();
  void refresh();
}

function goBack() {
  if (window.history.length > 1) router.back();
  else void router.push("/messages");
}

let socket: WebSocket | null = null;
let closed = false;
let liveTimer: number | undefined;
let wsReconnectTimer: number | undefined;

function mergeLatest() {
  if (chatId.value == null) return;
  const seq = pageSeq;
  void (async () => {
    try {
      const data = await fetchPage();
      if (seq !== pageSeq) return;
      const wasAtBottom = atBottom;
      const before = new Set(messages.value.map((m) => m.id));
      const merged = new Map(messages.value.map((m) => [m.id, m]));
      for (const item of data.items || []) merged.set(item.id, item);
      messages.value = [...merged.values()].sort((a, b) => a.id - b.id);
      markFresh((data.items || []).filter((item) => !before.has(item.id)).map((item) => item.id));
      if (wasAtBottom) scrollToLatest();
      scheduleScrollerResize();
    } catch {
      /* ignore transient refresh failures */
    }
  })();
}

function scheduleLiveRefresh() {
  window.clearTimeout(liveTimer);
  liveTimer = window.setTimeout(mergeLatest, 350);
}

function connectWs() {
  if (closed) return;
  if (socket) {
    socket.onclose = null;
    socket.onmessage = null;
    socket.close();
  }
  const proto = location.protocol === "https:" ? "wss" : "ws";
  socket = new WebSocket(`${proto}://${location.host}/ws`);
  socket.onmessage = (ev) => {
    try {
      const data = JSON.parse(ev.data);
      if (data.type === "chats-changed") {
        invalidateSourceChats();
        return;
      }
      if (data.type === "conversation-prefs") {
        if (data.kind === "source") invalidateSourceChats();
        return;
      }
      if (data.type === "media" && data.media && data.message_id != null) {
        const index = messages.value.findIndex((m) => m.id === data.message_id);
        if (index >= 0) {
          const message = messages.value[index];
          const media = Array.isArray(message.media) ? [...message.media] : [];
          const mediaIndex = media.findIndex((item) => item.id === data.media.id);
          if (mediaIndex >= 0) media[mediaIndex] = { ...media[mediaIndex], ...data.media };
          else media.push(data.media);
          messages.value[index] = { ...message, media } as typeof message;
        }
        return;
      }
      if (data.type !== "message" || !data.item) return;
      const item = data.item as Msg;
      invalidateSourceChats();
      const inChat =
        chatId.value == null ||
        (item.tg_chat_id === chatId.value &&
          (threadId.value == null || item.message_thread_id === threadId.value));
      if (!inChat) {
        scheduleLiveRefresh();
        return;
      }
      const wasAtBottom = atBottom;
      const idx = messages.value.findIndex((m) => m.id === item.id);
      if (idx >= 0) messages.value[idx] = item;
      else {
        const last = messages.value[messages.value.length - 1];
        if (!last || item.id > last.id) messages.value.push(item);
        else {
          messages.value = [...messages.value, item].sort((a, b) => a.id - b.id);
        }
        markFresh([item.id]);
        if (wasAtBottom) scrollToLatest();
        scheduleScrollerResize();
      }
    } catch {
      /* ignore malformed frames */
    }
  };
  socket.onclose = (event) => {
    if (closed) return;
    if (event.code === 4401 || event.code === 4403) {
      socket = null;
      window.dispatchEvent(new CustomEvent("vaultpup-auth-expired"));
      return;
    }
    window.clearTimeout(wsReconnectTimer);
    wsReconnectTimer = window.setTimeout(() => {
      if (!closed) connectWs();
    }, 2000);
  };
}

async function resetAndLoad() {
  pageSeq += 1;
  closeDetail();
  galleryOpen.value = false;
  messages.value = [];
  locallyRemovedIds.value = new Set();
  clearFresh();
  nextCursor.value = null;
  loadMoreFailed.value = false;
  loadingMore.value = false;
  atBottom = true;
  await load();
}

watch(
  () => [chatId.value, threadId.value] as const,
  () => {
    activeFilter.value = "all";
    searchOpen.value = false;
    void loadChatTitles();
    void resetAndLoad();
  },
);

watch(activeFilter, () => {
  scrollToLatest();
});

onMounted(async () => {
  window.addEventListener("tgv:chat-search", onChatSearchShortcut);
  await nextTick();
  void loadChatTitles();
  await load();
  if (closed) return;
  await consumeSearchShortcut();
  if (closed) return;
  connectWs();
});

onBeforeUnmount(() => {
  closed = true;
  pageSeq += 1;
  window.removeEventListener("tgv:chat-search", onChatSearchShortcut);
  window.clearTimeout(liveTimer);
  window.clearTimeout(replyNoticeTimer);
  window.clearTimeout(wsReconnectTimer);
  if (replyLoadTimer) clearTimeout(replyLoadTimer);
  scrollToLatestToken += 1;
  clearFresh();
  if (socket) {
    socket.onclose = null;
    socket.onmessage = null;
    socket.close();
    socket = null;
  }
});
</script>

<template>
  <div class="flex h-full min-h-0 flex-col bg-canvas">
    <PageHeader
      :title="title"
      :subtitle="headerSubtitle"
      :back="isChat"
      :back-label="t('chat.back')"
      :variant="isChat ? 'chat' : 'default'"
      @back="goBack"
    >
      <template v-if="isChat && chatId != null" #leading>
        <Avatar
          kind="chat"
          :id="chatId"
          :name="headerAvatarName"
          :size="38"
          class="hidden sm:inline-flex"
        />
      </template>
      <template #actions>
        <div class="flex items-center gap-1">
          <IconButton
            v-if="!selection.active"
            ref="searchTrigger"
            icon="search"
            :label="searchOpen ? t('common.close') : t('nav.search')"
            :size="17"
            :aria-expanded="searchOpen"
            aria-controls="chat-search"
            aria-keyshortcuts="Control+F Meta+F"
            @click="toggleSearch"
          />
          <IconButton
            v-if="isChat && isUltraWide"
            :icon="'info'"
            :label="railOpen ? t('chat.hideInfo') : t('chat.showInfo')"
            :size="17"
            @click="railOpen = !railOpen"
          />
          <IconButton
            v-if="messages.length && !selection.active"
            icon="select"
            :label="t('chat.bulk')"
            @click="toggleBulkMode"
          />
          <AppButton
            v-if="threadId != null"
            size="sm"
            @click="clearTopic"
          >
            {{ t("chat.clearTopic") }}
          </AppButton>
        </div>
      </template>
      <template v-if="searchOpen" #filters>
        <ChatSearchPanel
          id="chat-search"
          :chat-id="chatId"
          :chat-title="chatTitle || (chatId != null ? t('chat.sourceTitle', { id: chatId }) : '')"
          :show-source="!isChat"
          :titles="chatTitles"
          @select="openSearchResult"
          @close="closeSearch"
        />
      </template>
    </PageHeader>
    <p
      v-if="replyNotice"
      class="border-b border-line bg-warning/10 px-4 py-2 text-meta text-warning"
      aria-live="polite"
    >
      {{ replyNotice }}
    </p>

    <div class="flex min-h-0 flex-1">
      <div class="flex min-w-0 flex-1 flex-col">
        <BulkActionBar
          @changed="onBulkChanged"
          @deleted="onBulkChanged"
          @select-all="selection.set(visibleMessages.map((message) => message.id))"
        />

        <div class="chat-stage relative flex min-h-0 flex-1 flex-col" :class="isChat ? 'chat-stage--chat' : ''">
          <div v-if="loading" class="min-h-0 flex-1 overflow-hidden py-6">
            <div class="conversation-column">
              <ListSkeleton variant="messages" :count="3" :label="t('common.loading')" />
            </div>
          </div>
          <ErrorState
            v-else-if="loadFailed"
            :title="t('chat.loadFailed')"
            :retry-label="t('common.retry')"
            @retry="load"
          />
          <div v-else-if="messages.length === 0" class="flex flex-1 items-start justify-center py-6">
            <div class="conversation-column">
              <EmptyState
                icon="inbox"
                :title="t('chat.emptyTitle')"
                :hint="t('chat.emptyHint')"
              />
            </div>
          </div>
          <div
            v-else-if="visibleMessages.length === 0"
            class="flex flex-1 items-start justify-center py-6"
          >
            <div class="conversation-column">
              <EmptyState
                icon="search"
                :title="t('chat.filterEmptyTitle')"
                :hint="t('chat.filterEmptyHint')"
              >
                <div class="flex flex-wrap items-center justify-center gap-2">
                  <AppButton size="sm" @click="activeFilter = 'all'">
                    {{ t("chat.filterClear") }}
                  </AppButton>
                  <AppButton
                    v-if="nextCursor != null"
                    size="sm"
                    :loading="loadingMore"
                    @click="loadMore"
                  >
                    {{ loadingMore ? t("chat.loadingMore") : t("chat.loadMore") }}
                  </AppButton>
                </div>
              </EmptyState>
            </div>
          </div>
          <DynamicScroller
            v-else
            :key="chatScope.key"
            ref="scrollerRef"
            class="chat-scroller min-h-0 flex-1"
            :items="visibleMessages"
            :min-item-size="64"
            key-field="id"
            shift
            @scroll="onScroll"
          >
            <template #default="{ item, index, active }">
              <DynamicScrollerItem :item="item" :active="active">
                <div class="group" :class="isChat ? 'conversation-column' : 'feed-column'">
                  <ChatDateDivider
                    v-if="
                      !locallyRemovedIds.has(item.id) &&
                      isDayStart(item, index) &&
                      messageDayLabel(item.date)
                    "
                    :label="messageDayLabel(item.date)"
                  />
                  <MessageCard
                    :message="item"
                    :variant="isChat ? 'chat' : 'feed'"
                    :group-start="isGroupStart(item, index)"
                    :group-end="isGroupEnd(item, index)"
                    :show-source="!isChat"
                    :source-title="sourceTitleFor(item)"
                    :selectable="selection.active"
                    :selected="!selection.isStale && selection.ids.includes(item.id)"
                    :fresh="freshIds.has(item.id)"
                    @open="openDetail"
                    @edit="openEdit"
                    @local-reply="openLocalReply"
                    @reply="onReply"
                    @topic="onTopic"
                    @select="selection.toggle"
                    @deleted="onCardDeleted"
                    @restored="onCardRestored"
                    @updated="onCardUpdated"
                    @resized="onMessageResized"
                  />
                  <MessageLocalReplies
                    v-if="
                      !locallyRemovedIds.has(item.id) &&
                      localReplyLoaded.has(item.id) &&
                      ((localReplies[item.id]?.length ?? 0) > 0 || replyComposerId === item.id)
                    "
                    :message-id="item.id"
                    :replies="localReplies[item.id] || []"
                    compact
                    :show-composer="replyComposerId === item.id"
                    @update:replies="localReplies[item.id] = $event"
                    @open-composer="replyComposerId = item.id"
                  />
                  <div
                    v-else-if="
                      !locallyRemovedIds.has(item.id) &&
                      localReplyLoaded.has(item.id) &&
                      !selection.active
                    "
                    class="mt-1 hidden justify-start pl-1 md:flex"
                  >
                    <button
                      type="button"
                      class="invisible text-caption text-muted transition-colors hover:text-accent group-hover:visible group-focus-within:visible"
                      @click="openLocalReply(item.id)"
                    >{{ t("local.addReply") }}</button>
                  </div>
                </div>
              </DynamicScrollerItem>
            </template>
            <template #before>
              <div
                v-if="nextCursor != null || loadMoreFailed"
                class="mx-auto w-full max-w-[52rem] px-3 pb-1 pt-4 text-center sm:px-4"
              >
                <AppButton
                  v-if="nextCursor != null"
                  size="sm"
                  :loading="loadingMore"
                  @click="loadMore"
                >
                  {{ loadingMore ? t("chat.loadingMore") : t("chat.loadMore") }}
                </AppButton>
                <p v-if="loadMoreFailed" class="mt-2 text-meta text-danger">
                  {{ t("chat.loadMoreFailed") }}
                </p>
              </div>
            </template>
          </DynamicScroller>
        </div>
      </div>

      <aside
        v-if="detailId !== null && isWide"
        class="hidden w-[20rem] shrink-0 xl:flex"
      >
        <MessageDetail
          :key="detailId"
          :message-id="detailId"
          :auto-edit="detailAutoEdit"
          variant="inspector"
          @close="closeDetail"
          @changed="refresh"
          @deleted="onDeleted"
        />
      </aside>
      <aside
        v-else-if="showInfoRail"
        class="hidden w-[20rem] shrink-0 min-[1440px]:flex"
      >
        <ChatInfoRail
          :chat-id="chatId ?? 0"
          :title="chatTitle || t('chat.sourceTitle', { id: chatId ?? 0 })"
          :subtitle="headerSubtitle"
          :counts="filterCounts"
          :filter="activeFilter"
          :recent-media="recentMedia"
          @update:filter="activeFilter = $event"
          @open="openDetail"
          @open-gallery="galleryOpen = true"
          @close="railOpen = false"
        />
      </aside>
    </div>

    <MessageDetail
      v-if="detailId !== null && !isWide"
      :key="detailId"
      :message-id="detailId"
      :auto-edit="detailAutoEdit"
      @close="closeDetail"
      @changed="refresh"
      @deleted="onDeleted"
    />

    <ChatMediaGallery
      :open="galleryOpen"
      :messages="messages"
      @open="openGalleryMessage"
      @close="galleryOpen = false"
    />
  </div>
</template>

<style scoped>
.chat-stage {
  background-color: rgb(var(--color-canvas));
}

.chat-scroller {
  scrollbar-gutter: stable;
}

.conversation-column {
  width: 100%;
  max-width: 52rem;
  margin-inline: auto;
  padding-inline: 0.75rem;
  padding-block: 0.375rem;
}

.feed-column {
  width: 100%;
  max-width: 64rem;
  margin-inline: auto;
  padding-inline: 0.75rem;
}

@media (min-width: 640px) {
  .conversation-column,
  .feed-column {
    padding-inline: 1rem;
  }
}
</style>
