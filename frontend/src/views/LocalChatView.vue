<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import {
  api,
  type LocalThread,
  type LocalThreadAttachment,
  type LocalThreadMessage,
} from "../lib/api";
import { confirmDialog } from "../lib/confirm";
import { useI18n } from "../lib/i18n";
import ChatDateDivider from "../components/chat/ChatDateDivider.vue";
import ShareLinkPanel from "../components/ShareLinkPanel.vue";
import CollectionLinkPanel from "../components/CollectionLinkPanel.vue";
import Avatar from "../components/Avatar.vue";
import MaskedImage from "../components/MaskedImage.vue";
import { useProfile } from "../lib/profile";
import { formatMessageTime, isSameMessageDay, messageDayLabel } from "../components/chat/chatGroups";
import { mediaDownloadName } from "../lib/download-name";
import PageHeader from "../components/ui/PageHeader.vue";
import AppButton from "../components/ui/AppButton.vue";
import IconButton from "../components/ui/IconButton.vue";
import EmptyState from "../components/ui/EmptyState.vue";
import AppIcon from "../components/ui/AppIcon.vue";
import MessageContextMenu from "../components/chat/MessageContextMenu.vue";
import ClampedText from "../components/ui/ClampedText.vue";
import LocalThreadList from "../components/local/LocalThreadList.vue";
import { useMediaQuery } from "../composables/useMediaQuery";
import { lockBodyScroll } from "../lib/scroll-lock";
import { copyTextToClipboard } from "../lib/clipboard";
import { showToast } from "../lib/toast";

const { t } = useI18n();
const route = useRoute();
const { profile, loadProfile } = useProfile();
const threads = ref<LocalThread[]>([]);
const activeThreadId = ref<number | null>(null);
const messages = ref<LocalThreadMessage[]>([]);
const loadingThreads = ref(true);
const creatingThread = ref(false);
const loadingMessages = ref(false);
const loadingOlder = ref(false);
const hasMoreOlder = ref(false);
const olderCursor = ref<number | null>(null);
const olderError = ref("");
const sending = ref(false);
const text = ref("");
const files = ref<File[]>([]);
const error = ref("");
const titleDraft = ref("");
const searchQuery = ref("");
const replyTarget = ref<LocalThreadMessage | null>(null);
const editingId = ref<number | null>(null);
const editingText = ref("");
const editingFiles = ref<File[]>([]);
const expandedMessageIds = ref<Set<number>>(new Set());
const expandedMediaIds = ref<Set<number>>(new Set());
const editFileInput = ref<HTMLInputElement | null>(null);
let searchTimer: ReturnType<typeof setTimeout> | null = null;
const fileInput = ref<HTMLInputElement | null>(null);
const scroller = ref<HTMLElement | null>(null);
const shareMessage = ref<LocalThreadMessage | null>(null);
const shareClose = ref<HTMLButtonElement | null>(null);
const collectionThread = ref<LocalThread | null>(null);
const collectionClose = ref<HTMLButtonElement | null>(null);
let collectionTrigger: HTMLElement | null = null;
const isCompact = useMediaQuery("(max-width: 1023.98px)");
const composerPlaceholder = computed(() =>
  isCompact.value ? t("local.placeholderCompact") : t("local.placeholder"),
);
const searchOpen = ref(false);
const searchInput = ref<HTMLInputElement | null>(null);
const searchToggle = ref<{ focus: () => void } | null>(null);
const renamingThread = ref(false);
const threadDrawerOpen = ref(false);
const threadDrawerPanel = ref<HTMLElement | null>(null);
const threadPicker = ref<HTMLButtonElement | null>(null);
let threadDrawerTrigger: HTMLElement | null = null;
let releaseThreadDrawerScroll: (() => void) | null = null;

const threadMenuOpen = ref(false);
const threadMenuX = ref(0);
const threadMenuY = ref(0);
const threadMenuTrigger = ref<HTMLElement | null>(null);
const followLatest = ref(true);

type MenuAction = {
  id: string;
  label: string;
  destructive?: boolean;
  dividerBefore?: boolean;
};

const messageMenuOpen = ref(false);
const messageMenuX = ref(0);
const messageMenuY = ref(0);
const messageMenuTarget = ref<LocalThreadMessage | null>(null);
const messageMenuTrigger = ref<HTMLElement | null>(null);
const pendingNewMessages = ref(0);

const messageMenuItems = computed<MenuAction[]>(() => {
  const message = messageMenuTarget.value;
  if (!message) return [];
  const items: MenuAction[] = [
    { id: "reply", label: t("local.reply") },
    { id: "edit", label: t("local.edit") },
  ];
  if (message.text) items.push({ id: "copy-text", label: t("chat.copyText") });
  items.push({ id: "share", label: t("chat.shareMessage") });
  items.push({
    id: "delete",
    label: t("local.deleteMessage"),
    destructive: true,
    dividerBefore: true,
  });
  return items;
});

const activeThread = computed(
  () => threads.value.find((item) => item.id === activeThreadId.value) ?? null,
);

const threadMenuItems = computed<MenuAction[]>(() => {
  if (!activeThread.value) return [];
  return [
    { id: "rename", label: t("local.renameThread") },
    { id: "collect", label: t("collect.manage") },
    { id: "refresh", label: t("common.refresh") },
    {
      id: "delete",
      label: t("local.deleteThread"),
      destructive: true,
      dividerBefore: true,
    },
  ];
});

watch(activeThread, (thread) => {
  const editingDesktopTitle = document.activeElement?.id === "local-thread-title";
  if (renamingThread.value || editingDesktopTitle) return;
  titleDraft.value = thread?.title ?? "";
}, { immediate: true });

let prefSocket: WebSocket | null = null;
let prefClosed = false;
let prefReconnectTimer: number | undefined;
let prefRefreshTimer: number | undefined;

function scheduleThreadListRefresh() {
  if (prefRefreshTimer) window.clearTimeout(prefRefreshTimer);
  prefRefreshTimer = window.setTimeout(() => {
    prefRefreshTimer = undefined;
    void loadThreads();
  }, 160);
}

function connectPrefEvents() {
  if (prefClosed || typeof WebSocket === "undefined") return;
  if (prefSocket) {
    prefSocket.onclose = null;
    prefSocket.onmessage = null;
    prefSocket.close();
  }
  const proto = location.protocol === "https:" ? "wss" : "ws";
  prefSocket = new WebSocket(`${proto}://${location.host}/ws`);
  prefSocket.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data);
      if (data.type === "conversation-prefs" && data.kind === "local") {
        scheduleThreadListRefresh();
      } else if (data.type === "chats-changed") {
        scheduleThreadListRefresh();
      } else if (data.type === "local-thread-message") {
        scheduleThreadListRefresh();
        const threadId = Number(data.thread_id);
        if (!Number.isInteger(threadId) || threadId !== activeThreadId.value) return;
        if (
          editingId.value == null &&
          !searchQuery.value.trim() &&
          followLatest.value
        ) {
          pendingNewMessages.value = 0;
          void loadMessages(threadId, "");
        } else {
          pendingNewMessages.value += 1;
        }
      }
    } catch {
      /* ignore malformed frames */
    }
  };
  prefSocket.onclose = (event) => {
    if (prefClosed || event.code === 4401 || event.code === 4403) return;
    if (prefReconnectTimer) window.clearTimeout(prefReconnectTimer);
    prefReconnectTimer = window.setTimeout(() => {
      if (!prefClosed) connectPrefEvents();
    }, 2000);
  };
}

function formatSize(bytes: number | null | undefined): string {
  if (!bytes || !Number.isFinite(bytes) || bytes <= 0) return "";
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  let index = 0;
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024;
    index += 1;
  }
  return `${value.toFixed(value >= 100 ? 0 : 1)} ${units[index]}`;
}

function isImage(mime: string | null): boolean {
  return Boolean(mime?.startsWith("image/"));
}

function imageAttachments(message: LocalThreadMessage): LocalThreadAttachment[] {
  return (message.attachments ?? []).filter((attachment) => isImage(attachment.mime));
}

function hasCollapsibleImages(message: LocalThreadMessage): boolean {
  return imageAttachments(message).length > 1;
}

function isMediaExpanded(messageId: number): boolean {
  return expandedMediaIds.value.has(messageId);
}

function isAttachmentVisible(message: LocalThreadMessage, attachment: LocalThreadAttachment): boolean {
  if (!isImage(attachment.mime)) return true;
  const images = imageAttachments(message);
  if (images.length <= 1 || isMediaExpanded(message.id)) return true;
  return images[0].id === attachment.id;
}

function isFirstImage(message: LocalThreadMessage, attachment: LocalThreadAttachment): boolean {
  return isImage(attachment.mime) && imageAttachments(message)[0]?.id === attachment.id;
}

function toggleMessageMedia(messageId: number): void {
  const next = new Set(expandedMediaIds.value);
  if (next.has(messageId)) next.delete(messageId);
  else next.add(messageId);
  expandedMediaIds.value = next;
}

function setMessageExpanded(messageId: number, expanded: boolean): void {
  const next = new Set(expandedMessageIds.value);
  if (expanded) next.add(messageId);
  else next.delete(messageId);
  expandedMessageIds.value = next;
}

function messageAuthor(message: LocalThreadMessage): string {
  if (message.origin === "collection") {
    return (
      message.author_display_name ||
      message.author ||
      t("collect.guestAuthor")
    );
  }
  return (
    message.author_display_name ||
    message.author ||
    profile.value?.display_name ||
    profile.value?.username ||
    t("common.unknown")
  );
}

function messageAvatarUrl(message: LocalThreadMessage): string | null {
  if (message.origin === "collection") return message.author_avatar_url;
  return message.author_avatar_url || profile.value?.avatar_url || null;
}

function positiveQueryInt(value: unknown): number | null {
  const raw = Array.isArray(value) ? value[0] : value;
  if (typeof raw !== "string" && typeof raw !== "number") return null;
  const parsed = Number(raw);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null;
}

async function focusLocalMessage(messageId: number): Promise<boolean> {
  await nextTick();
  const element = document.getElementById(`local-message-${messageId}`);
  if (!element) return false;
  element.scrollIntoView({ block: "center" });
  element.focus({ preventScroll: true });
  return true;
}

async function revealMessage(threadId: number, messageId: number): Promise<boolean> {
  if (await focusLocalMessage(messageId)) return true;
  for (let page = 0; page < 10; page += 1) {
    if (activeThreadId.value !== threadId || olderCursor.value == null) break;
    const before = messages.value.length;
    await loadOlderMessages();
    if (messages.value.length === before) break;
    if (await focusLocalMessage(messageId)) return true;
  }
  return false;
}

async function loadThreads() {
  loadingThreads.value = true;
  try {
    const result = await api.listLocalThreads();
    threads.value = result.items;
    if (!activeThreadId.value && threads.value.length) {
      const requestedThread = positiveQueryInt(route.query.thread);
      const requestedMessage = positiveQueryInt(route.query.message);
      const initialThread =
        requestedThread != null && threads.value.some((item) => item.id === requestedThread)
          ? requestedThread
          : threads.value[0].id;
      await selectThread(initialThread);
      if (requestedThread === initialThread && requestedMessage != null) {
        const found = await revealMessage(initialThread, requestedMessage);
        if (!found) showToast(t("local.messageNotFound"), "error");
      }
    } else if (activeThreadId.value && !threads.value.some((item) => item.id === activeThreadId.value)) {
      activeThreadId.value = threads.value[0]?.id ?? null;
      messages.value = [];
      if (activeThreadId.value) await selectThread(activeThreadId.value);
    }
  } catch (e) {
    error.value = (e as Error).message || t("local.loadFailed");
  } finally {
    loadingThreads.value = false;
  }
}

let messagesSeq = 0;
let suppressSearchWatch = false;
let scrollPinToken = 0;
let scrollPinUntil = 0;

function cancelSearchTimer() {
  if (searchTimer) {
    clearTimeout(searchTimer);
    searchTimer = null;
  }
}

function onUserScrollIntent() {
  scrollPinToken += 1;
  scrollPinUntil = 0;
}

function scrollToLatest(behavior: ScrollBehavior = "auto") {
  const container = scroller.value;
  if (!container || !followLatest.value) return;
  if (behavior !== "auto") {
    scrollPinToken += 1;
    container.scrollTo({ top: container.scrollHeight, behavior });
    return;
  }
  const token = ++scrollPinToken;
  scrollPinUntil = Date.now() + 600;
  let frames = 0;
  const pin = () => {
    if (token !== scrollPinToken || !followLatest.value) return;
    const el = scroller.value;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
    frames += 1;
    if (frames < 30) {
      window.requestAnimationFrame(pin);
    } else {
      scrollPinUntil = 0;
    }
  };
  void nextTick(pin);
}

function onScrollerScroll() {
  const container = scroller.value;
  if (!container) return;
  if (loadingMessages.value || Date.now() < scrollPinUntil) return;
  followLatest.value =
    container.scrollHeight - container.scrollTop - container.clientHeight < 72;
}

function onMessageMediaLoad() {
  window.requestAnimationFrame(() => {
    if (followLatest.value) scrollToLatest("auto");
  });
}

async function loadMessages(threadId: number, keyword = searchQuery.value) {
  const seq = ++messagesSeq;
  loadingMessages.value = true;
  error.value = "";
  olderError.value = "";
  followLatest.value = !keyword.trim();
  try {
    const result = await api.listLocalThreadMessages(threadId, keyword, null);
    if (seq !== messagesSeq || activeThreadId.value !== threadId) return;
    messages.value = result.items || [];
    hasMoreOlder.value = Boolean(result.has_more) && !keyword.trim();
    olderCursor.value = result.next_cursor ?? null;
    loadingMessages.value = false;
    if (!keyword.trim()) {
      await nextTick();
      followLatest.value = true;
      scrollToLatest();
    }
  } catch (e) {
    if (seq === messagesSeq && activeThreadId.value === threadId) {
      error.value = (e as Error).message || t("local.loadFailed");
    }
  } finally {
    if (seq === messagesSeq) loadingMessages.value = false;
  }
}

async function loadOlderMessages() {
  const threadId = activeThreadId.value;
  const beforeId = olderCursor.value;
  if (!threadId || beforeId == null || loadingOlder.value || searchQuery.value.trim()) return;
  const seq = ++messagesSeq;
  loadingOlder.value = true;
  olderError.value = "";
  const container = scroller.value;
  const previousHeight = container?.scrollHeight ?? 0;
  const previousTop = container?.scrollTop ?? 0;
  try {
    const result = await api.listLocalThreadMessages(threadId, "", beforeId);
    if (seq !== messagesSeq || activeThreadId.value !== threadId) return;
    messages.value = [...(result.items || []), ...messages.value];
    hasMoreOlder.value = Boolean(result.has_more);
    olderCursor.value = result.next_cursor ?? null;
    await nextTick();
    if (container) {
      container.scrollTop = previousTop + (container.scrollHeight - previousHeight);
    }
    followLatest.value = false;
  } catch (e) {
    if (seq === messagesSeq) {
      olderError.value = (e as Error).message || t("local.loadOlderFailed");
    }
  } finally {
    loadingOlder.value = false;
  }
}

async function selectThread(id: number) {
  activeThreadId.value = id;
  scrollPinToken += 1;
  scrollPinUntil = 0;
  pendingNewMessages.value = 0;
  threadDrawerOpen.value = false;
  if (renamingThread.value) {
    renamingThread.value = false;
    titleDraft.value = activeThread.value?.title ?? "";
  }
  cancelSearchTimer();
  searchOpen.value = false;
  suppressSearchWatch = true;
  searchQuery.value = "";
  suppressSearchWatch = false;
  messages.value = [];
  expandedMessageIds.value = new Set();
  expandedMediaIds.value = new Set();
  hasMoreOlder.value = false;
  olderCursor.value = null;
  loadingOlder.value = false;
  followLatest.value = true;
  replyTarget.value = null;
  editingId.value = null;
  olderError.value = "";
  await loadMessages(id, "");
}

watch(
  searchQuery,
  (value) => {
    cancelSearchTimer();
    if (suppressSearchWatch) return;
    const threadId = activeThreadId.value;
    if (!threadId) return;
    searchTimer = setTimeout(() => {
      searchTimer = null;
      void loadMessages(threadId, value);
    }, 250);
  },
  { flush: "sync" },
);

watch(threadDrawerOpen, async (open) => {
  if (open) {
    if (!releaseThreadDrawerScroll) releaseThreadDrawerScroll = lockBodyScroll();
    await nextTick();
    threadDrawerPanel.value?.focus();
    return;
  }
  releaseThreadDrawerScroll?.();
  releaseThreadDrawerScroll = null;
  const trigger = threadDrawerTrigger;
  threadDrawerTrigger = null;
  if (trigger && isCompact.value) {
    await nextTick();
    trigger.focus();
  }
});

watch(isCompact, (compact) => {
  if (compact) {
    if (searchQuery.value) searchOpen.value = true;
    return;
  }
  threadDrawerOpen.value = false;
  searchOpen.value = false;
  if (renamingThread.value) {
    renamingThread.value = false;
    titleDraft.value = activeThread.value?.title ?? "";
  }
});

onBeforeUnmount(() => {
  prefClosed = true;
  cancelSearchTimer();
  clearMessageLongPress();
  window.clearTimeout(suppressMessageClickTimer);
  window.clearTimeout(prefReconnectTimer);
  window.clearTimeout(prefRefreshTimer);
  if (prefSocket) {
    prefSocket.onclose = null;
    prefSocket.onmessage = null;
    prefSocket.close();
    prefSocket = null;
  }
  releaseThreadDrawerScroll?.();
  releaseThreadDrawerScroll = null;
});

async function createThread() {
  if (creatingThread.value) return;
  creatingThread.value = true;
  error.value = "";
  threadDrawerOpen.value = false;
  try {
    const thread = await api.createLocalThread(t("local.defaultTitle"));
    messagesSeq += 1;
    loadingMessages.value = false;
    loadingOlder.value = false;
    olderError.value = "";
    // 先本地插入到置顶会话之后，再以服务端排序为准刷新，避免新会话跳到置顶上方。
    threads.value = [
      ...threads.value.filter((item) => item.pinned),
      thread,
      ...threads.value.filter((item) => !item.pinned),
    ];
    activeThreadId.value = thread.id;
    pendingNewMessages.value = 0;
    titleDraft.value = thread.title;
    messages.value = [];
    expandedMessageIds.value = new Set();
    expandedMediaIds.value = new Set();
    hasMoreOlder.value = false;
    olderCursor.value = null;
    replyTarget.value = null;
    editingId.value = null;
    editingText.value = "";
    editingFiles.value = [];
    cancelSearchTimer();
    searchOpen.value = false;
    suppressSearchWatch = true;
    searchQuery.value = "";
    suppressSearchWatch = false;
    await loadThreads();
    await nextTick();
    if (isCompact.value) {
      await startRenameThread();
    } else {
      document.getElementById("local-thread-title")?.focus();
    }
  } catch (e) {
    error.value = (e as Error).message || t("local.createFailed");
  } finally {
    creatingThread.value = false;
  }
}

async function startRenameThread() {
  const thread = activeThread.value;
  if (!thread) return;
  searchOpen.value = false;
  cancelSearchTimer();
  if (searchQuery.value) {
    suppressSearchWatch = true;
    searchQuery.value = "";
    suppressSearchWatch = false;
    void loadMessages(thread.id, "");
  }
  titleDraft.value = thread.title;
  renamingThread.value = true;
  await nextTick();
  document.getElementById("local-thread-rename")?.focus();
}

async function finishRenameThread(save: boolean) {
  if (save) {
    await saveThreadTitle();
  } else if (activeThread.value) {
    titleDraft.value = activeThread.value.title;
  }
  renamingThread.value = false;
  await nextTick();
  threadPicker.value?.focus();
}

async function saveThreadTitle() {
  const thread = activeThread.value;
  if (!thread) return;
  const title = titleDraft.value.trim();
  if (!title || title === thread.title) {
    titleDraft.value = thread.title;
    return;
  }
  error.value = "";
  try {
    const updated = await api.updateLocalThread(thread.id, title);
    const target = threads.value.find((item) => item.id === thread.id);
    if (target) target.title = updated.title;
    titleDraft.value = updated.title;
  } catch (e) {
    error.value = (e as Error).message || t("local.renameFailed");
    titleDraft.value = thread.title;
  }
}

function isImeEvent(event: KeyboardEvent): boolean {
  return event.isComposing || event.keyCode === 229;
}

function onThreadTitleKeydown(event: KeyboardEvent) {
  if (isImeEvent(event) || event.key !== "Enter") return;
  event.preventDefault();
  void saveThreadTitle();
}

function onRenameKeydown(event: KeyboardEvent) {
  if (isImeEvent(event)) return;
  if (event.key === "Enter") {
    event.preventDefault();
    void finishRenameThread(true);
  } else if (event.key === "Escape") {
    event.preventDefault();
    void finishRenameThread(false);
  }
}

function onComposerKeydown(event: KeyboardEvent) {
  if (isImeEvent(event)) return;
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
    event.preventDefault();
    void send();
  }
}

function onEditKeydown(event: KeyboardEvent, message: LocalThreadMessage) {
  if (isImeEvent(event) || !(event.ctrlKey || event.metaKey) || event.key !== "Enter") return;
  event.preventDefault();
  void saveEdit(message);
}

async function toggleSearch() {
  if (searchOpen.value) {
    searchOpen.value = false;
    if (searchQuery.value) searchQuery.value = "";
    await nextTick();
    searchToggle.value?.focus();
    return;
  }
  searchOpen.value = true;
  await nextTick();
  searchInput.value?.focus();
}

function openThreadDrawer(event: MouseEvent) {
  threadDrawerTrigger = event.currentTarget as HTMLElement | null;
  threadDrawerOpen.value = true;
}

function closeThreadDrawer() {
  threadDrawerOpen.value = false;
}

function threadDrawerFocusables(): HTMLElement[] {
  if (!threadDrawerPanel.value) return [];
  return Array.from(
    threadDrawerPanel.value.querySelectorAll<HTMLElement>(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    ),
  ).filter((element) => element.offsetParent !== null);
}

function onThreadDrawerKeydown(event: KeyboardEvent) {
  if (event.key === "Escape") {
    event.preventDefault();
    closeThreadDrawer();
    return;
  }
  if (event.key !== "Tab") return;
  const items = threadDrawerFocusables();
  if (!items.length) {
    event.preventDefault();
    return;
  }
  const first = items[0];
  const last = items[items.length - 1];
  const active = document.activeElement as HTMLElement | null;
  if (!active || !threadDrawerPanel.value?.contains(active)) {
    event.preventDefault();
    first.focus();
    return;
  }
  if (event.shiftKey && (active === first || active === threadDrawerPanel.value)) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && active === last) {
    event.preventDefault();
    first.focus();
  }
}

async function refreshThreads() {
  const previousId = activeThreadId.value;
  await loadThreads();
  if (previousId != null && activeThreadId.value === previousId) {
    cancelSearchTimer();
    await loadMessages(previousId);
  }
}

async function setThreadPinned(id: number, pinned: boolean) {
  try {
    await api.setConversationPinned("local", id, pinned);
    await loadThreads();
  } catch {
    showToast(t("conversation.pinFailed"), "error");
  }
}

async function saveThreadOrder(ids: number[], pinned: boolean) {
  try {
    await api.setConversationOrder("local", ids, pinned);
  } catch {
    showToast(t("conversation.orderFailed"), "error");
  } finally {
    await loadThreads();
  }
}

async function resetThreadOrder() {
  try {
    await api.resetConversationOrder("local");
    await loadThreads();
  } catch {
    showToast(t("conversation.orderFailed"), "error");
  }
}

async function renameThreadFromList(thread: LocalThread) {
  if (activeThreadId.value !== thread.id) await selectThread(thread.id);
  if (isCompact.value) {
    await startRenameThread();
    return;
  }
  await nextTick();
  const input = document.getElementById("local-thread-title") as HTMLInputElement | null;
  input?.focus();
  input?.select();
}

function openThreadMenu(event: MouseEvent) {
  const target = event.currentTarget as HTMLElement | null;
  if (!target) return;
  const rect = target.getBoundingClientRect();
  threadMenuTrigger.value = target;
  threadMenuX.value = rect.right + 4;
  threadMenuY.value = rect.bottom + 4;
  threadMenuOpen.value = true;
}

function closeThreadMenu(reason: "escape" | "outside" | "select" | "viewport" = "outside") {
  const trigger = threadMenuTrigger.value;
  threadMenuOpen.value = false;
  threadMenuTrigger.value = null;
  if ((reason === "escape" || reason === "select") && trigger) {
    void nextTick(() => trigger.focus());
  }
}

async function onThreadMenuSelect(id: string) {
  const thread = activeThread.value;
  const trigger = threadMenuTrigger.value;
  if (!thread) return;
  closeThreadMenu("select");
  if (id === "rename") {
    await startRenameThread();
  } else if (id === "collect") {
    openCollection(trigger);
  } else if (id === "refresh") {
    await refreshThreads();
    await nextTick();
    if (trigger?.isConnected) trigger.focus();
  } else if (id === "delete") {
    await removeThread(thread);
  }
}

async function removeThread(thread: LocalThread) {
  const ok = await confirmDialog({
    message: t("local.deleteThreadConfirm", { title: thread.title }),
    danger: true,
  });
  if (!ok) return;
  error.value = "";
  try {
    await api.deleteLocalThread(thread.id);
    threads.value = threads.value.filter((item) => item.id !== thread.id);
    if (activeThreadId.value === thread.id) {
      activeThreadId.value = threads.value[0]?.id ?? null;
      messages.value = [];
      expandedMessageIds.value = new Set();
      expandedMediaIds.value = new Set();
      renamingThread.value = false;
      if (activeThreadId.value) {
        await selectThread(activeThreadId.value);
      } else {
        cancelSearchTimer();
        replyTarget.value = null;
        editingId.value = null;
        searchOpen.value = false;
        suppressSearchWatch = true;
        searchQuery.value = "";
        suppressSearchWatch = false;
      }
    }
    showToast(t("local.threadMovedToTrash"), "info", 8000, {
      label: t("common.undo"),
      run: async () => {
        try {
          await api.restoreLocalThread(thread.id);
          await loadThreads();
          if (threads.value.some((item) => item.id === thread.id)) {
            await selectThread(thread.id);
          }
        } catch {
          showToast(t("local.undoFailed"), "error");
        }
      },
    });
  } catch (e) {
    error.value = (e as Error).message || t("local.deleteFailed");
  }
}

function addFiles(picked: File[]) {
  if (picked.length) files.value.push(...picked);
}

function pickFiles(event: Event) {
  const input = event.target as HTMLInputElement;
  addFiles(Array.from(input.files || []));
  input.value = "";
}

function onComposerPaste(event: ClipboardEvent) {
  const picked = Array.from(event.clipboardData?.files || []);
  if (!picked.length) return;
  event.preventDefault();
  addFiles(picked);
}

let shareTrigger: HTMLElement | null = null;

function share(message: LocalThreadMessage, trigger?: HTMLElement | null) {
  shareTrigger = trigger ?? (document.activeElement as HTMLElement | null);
  shareMessage.value = message;
  void nextTick(() => shareClose.value?.focus());
}

function closeShare() {
  const trigger = shareTrigger;
  shareMessage.value = null;
  shareTrigger = null;
  if (trigger) void nextTick(() => trigger.focus());
}

function onShareKeydown(event: KeyboardEvent) {
  if (event.key === "Escape") {
    event.preventDefault();
    closeShare();
    return;
  }
  if (event.key !== "Tab") return;
  const dialog = event.currentTarget as HTMLElement | null;
  if (!dialog) return;
  const focusables = Array.from(
    dialog.querySelectorAll<HTMLElement>(
      'a[href], button:not([disabled]), input, select, textarea, [tabindex]:not([tabindex="-1"])',
    ),
  ).filter((element) => element.offsetParent !== null);
  if (!focusables.length) {
    event.preventDefault();
    dialog.focus();
    return;
  }
  const first = focusables[0];
  const last = focusables[focusables.length - 1];
  const active = document.activeElement as HTMLElement | null;
  if (!active || !dialog.contains(active)) {
    event.preventDefault();
    (event.shiftKey ? last : first).focus();
    return;
  }
  if (event.shiftKey && active === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && active === last) {
    event.preventDefault();
    first.focus();
  }
}

function openCollection(
  trigger?: HTMLElement | null,
  threadOverride?: LocalThread | null,
) {
  const thread = threadOverride ?? activeThread.value;
  if (!thread) return;
  collectionTrigger = trigger ?? (document.activeElement as HTMLElement | null);
  collectionThread.value = thread;
  void nextTick(() => collectionClose.value?.focus());
}

function closeCollection() {
  const trigger = collectionTrigger;
  collectionThread.value = null;
  collectionTrigger = null;
  if (trigger) void nextTick(() => trigger.focus());
}

function onCollectionKeydown(event: KeyboardEvent) {
  if (event.key === "Escape") {
    event.preventDefault();
    closeCollection();
    return;
  }
  if (event.key !== "Tab") return;
  const dialog = event.currentTarget as HTMLElement | null;
  if (!dialog) return;
  const focusables = Array.from(
    dialog.querySelectorAll<HTMLElement>(
      'a[href], button:not([disabled]), input, select, textarea, [tabindex]:not([tabindex="-1"])',
    ),
  ).filter((element) => element.offsetParent !== null);
  if (!focusables.length) {
    event.preventDefault();
    dialog.focus();
    return;
  }
  const first = focusables[0];
  const last = focusables[focusables.length - 1];
  const active = document.activeElement as HTMLElement | null;
  if (!active || !dialog.contains(active)) {
    event.preventDefault();
    (event.shiftKey ? last : first).focus();
    return;
  }
  if (event.shiftKey && active === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && active === last) {
    event.preventDefault();
    first.focus();
  }
}

async function showPendingMessages() {
  const threadId = activeThreadId.value;
  if (!threadId) return;
  pendingNewMessages.value = 0;
  await loadMessages(threadId, searchQuery.value);
  await nextTick();
  scrollToLatest("smooth");
}

function removeFile(index: number) {
  files.value.splice(index, 1);
}

async function send() {
  const threadId = activeThreadId.value;
  if (!threadId || sending.value) return;
  const body = text.value.trim();
  if (!body && !files.value.length) return;
  sending.value = true;
  error.value = "";
  try {
    const message = await api.createLocalThreadMessage(
      threadId,
      body,
      files.value,
      replyTarget.value?.id ?? null,
    );
    const alreadyLoaded =
      activeThreadId.value === threadId &&
      messages.value.some((item) => item.id === message.id);
    if (activeThreadId.value === threadId) {
      if (!searchQuery.value.trim() && !alreadyLoaded) {
        followLatest.value = true;
        messages.value.push(message);
      }
      text.value = "";
      files.value = [];
      replyTarget.value = null;
    }
    const thread = threads.value.find((item) => item.id === threadId);
    if (thread && !alreadyLoaded) {
      thread.message_count += 1;
      thread.last_message_at = message.created_at;
      thread.updated_at = message.created_at;
    }
    if (activeThreadId.value === threadId) {
      await nextTick();
      scrollToLatest("smooth");
    }
  } catch (e) {
    error.value = (e as Error).message || t("local.sendFailed");
  } finally {
    sending.value = false;
  }
}

function startReply(message: LocalThreadMessage) {
  replyTarget.value = message;
}

function cancelReply() {
  replyTarget.value = null;
}

function replyPreview(message: LocalThreadMessage): string {
  if (message.reply_snapshot) return message.reply_snapshot;
  const target = messages.value.find((item) => item.id === message.reply_to_id);
  return target?.text || t("local.replyMissing");
}

function jumpToMessage(id: number | null) {
  if (!id) return;
  const element = document.getElementById(`local-message-${id}`);
  if (!element) {
    showToast(t("local.messageNotFound"), "error");
    return;
  }
  element.scrollIntoView({ behavior: "smooth", block: "center" });
}

function startEdit(message: LocalThreadMessage) {
  editingId.value = message.id;
  editingText.value = message.text || "";
  editingFiles.value = [];
}

function cancelEdit() {
  editingId.value = null;
  editingText.value = "";
  editingFiles.value = [];
}

function pickEditFiles(event: Event) {
  const input = event.target as HTMLInputElement;
  editingFiles.value.push(...Array.from(input.files || []));
  input.value = "";
}

function onEditPaste(event: ClipboardEvent) {
  const picked = Array.from(event.clipboardData?.files || []);
  if (!picked.length) return;
  event.preventDefault();
  editingFiles.value.push(...picked);
}

function removeEditFile(index: number) {
  editingFiles.value.splice(index, 1);
}

async function saveEdit(message: LocalThreadMessage) {
  if (editingId.value !== message.id) return;
  error.value = "";
  try {
    let updated = await api.updateLocalThreadMessage(message.id, editingText.value);
    if (editingFiles.value.length) {
      updated = await api.addLocalThreadMessageFiles(message.id, editingFiles.value);
    }
    const index = messages.value.findIndex((item) => item.id === message.id);
    if (index >= 0) messages.value[index] = updated;
    expandedMessageIds.value = new Set(expandedMessageIds.value).add(message.id);
    cancelEdit();
  } catch (e) {
    error.value = (e as Error).message || t("local.editFailed");
  }
}

async function removeMessage(message: LocalThreadMessage) {
  const ok = await confirmDialog({ message: t("local.deleteMessageConfirm"), danger: true });
  if (!ok) return;
  error.value = "";
  try {
    await api.deleteLocalThreadMessage(message.id);
    messages.value = messages.value.filter((item) => item.id !== message.id);
    if (expandedMessageIds.value.has(message.id)) {
      const next = new Set(expandedMessageIds.value);
      next.delete(message.id);
      expandedMessageIds.value = next;
    }
    if (expandedMediaIds.value.has(message.id)) {
      const next = new Set(expandedMediaIds.value);
      next.delete(message.id);
      expandedMediaIds.value = next;
    }
    if (replyTarget.value?.id === message.id) replyTarget.value = null;
    if (editingId.value === message.id) cancelEdit();
    const thread = threads.value.find((item) => item.id === message.thread_id);
    if (thread && thread.message_count > 0) thread.message_count -= 1;
    const threadId = message.thread_id;
    const messageId = message.id;
    showToast(t("local.movedToTrash"), "info", 8000, {
      label: t("common.undo"),
      run: async () => {
        try {
          await api.restoreLocalThreadMessage(messageId);
          if (activeThreadId.value === threadId) {
            await loadMessages(threadId, searchQuery.value);
          }
          void loadThreads();
        } catch {
          showToast(t("local.undoFailed"), "error");
        }
      },
    });
  } catch (e) {
    error.value = (e as Error).message || t("local.deleteFailed");
  }
}

function openMessageMenu(message: LocalThreadMessage, x: number, y: number, trigger: HTMLElement | null) {
  messageMenuTarget.value = message;
  messageMenuTrigger.value = trigger;
  messageMenuX.value = x;
  messageMenuY.value = y;
  messageMenuOpen.value = true;
}

function closeMessageMenu(reason: "escape" | "outside" | "select" | "viewport") {
  const trigger = messageMenuTrigger.value;
  messageMenuOpen.value = false;
  messageMenuTarget.value = null;
  messageMenuTrigger.value = null;
  if ((reason === "escape" || reason === "select") && trigger) {
    void nextTick(() => trigger.focus());
  }
}

function openMessageMenuAt(event: MouseEvent, message: LocalThreadMessage) {
  event.preventDefault();
  event.stopPropagation();
  openMessageMenu(
    message,
    event.clientX,
    event.clientY,
    event.currentTarget as HTMLElement | null,
  );
}

function openMessageMenuFromButton(event: MouseEvent, message: LocalThreadMessage) {
  event.preventDefault();
  event.stopPropagation();
  const target = event.currentTarget as HTMLElement | null;
  if (!target) return;
  const rect = target.getBoundingClientRect();
  openMessageMenu(message, rect.right + 4, rect.bottom + 4, target);
}

function onMessageKeydown(event: KeyboardEvent, message: LocalThreadMessage) {
  const target = event.currentTarget as HTMLElement | null;
  const isMenuKey =
    event.key === "ContextMenu" ||
    (event.shiftKey && event.key === "F10") ||
    (event.key.toLowerCase() === "m" &&
      event.target === target &&
      !event.altKey &&
      !event.ctrlKey &&
      !event.metaKey);
  if (!isMenuKey || !target) return;
  event.preventDefault();
  const rect = target.getBoundingClientRect();
  openMessageMenu(message, rect.left + 16, rect.top + 12, target);
}

function onMessageMenuSelect(id: string) {
  const message = messageMenuTarget.value;
  const trigger = messageMenuTrigger.value;
  closeMessageMenu("select");
  if (!message) return;
  if (id === "copy-text") {
    void copyTextToClipboard(message.text || "").then((ok) => {
      showToast(ok ? t("chat.textCopied") : t("share.copyFailed"), ok ? "success" : "error");
    });
  } else if (id === "reply") {
    startReply(message);
  } else if (id === "edit") {
    startEdit(message);
  } else if (id === "share") {
    share(message, trigger);
  } else if (id === "delete") {
    void removeMessage(message);
  }
}

let menuLongPressTimer: number | undefined;
let menuLongPressOrigin = { x: 0, y: 0 };
let menuLongPressMessage: LocalThreadMessage | null = null;
let menuLongPressTrigger: HTMLElement | null = null;
let suppressMessageClick = false;
let suppressMessageClickTimer: number | undefined;

function clearMessageLongPress() {
  if (menuLongPressTimer !== undefined) {
    window.clearTimeout(menuLongPressTimer);
    menuLongPressTimer = undefined;
  }
  menuLongPressMessage = null;
  menuLongPressTrigger = null;
}

function armMessageClickSuppression() {
  suppressMessageClick = true;
  window.clearTimeout(suppressMessageClickTimer);
  suppressMessageClickTimer = window.setTimeout(() => {
    suppressMessageClick = false;
  }, 700);
}

function onMessageClickCapture(event: MouseEvent) {
  if (!suppressMessageClick) return;
  suppressMessageClick = false;
  event.preventDefault();
  event.stopPropagation();
}

function onMessagePointerDown(event: PointerEvent, message: LocalThreadMessage) {
  if (event.pointerType === "mouse" || event.button !== 0) return;
  clearMessageLongPress();
  menuLongPressOrigin = { x: event.clientX, y: event.clientY };
  menuLongPressMessage = message;
  menuLongPressTrigger = event.currentTarget as HTMLElement | null;
  menuLongPressTimer = window.setTimeout(() => {
    menuLongPressTimer = undefined;
    armMessageClickSuppression();
    if (menuLongPressMessage) {
      openMessageMenu(
        menuLongPressMessage,
        menuLongPressOrigin.x,
        menuLongPressOrigin.y,
        menuLongPressTrigger,
      );
    }
  }, 550);
}

function onMessagePointerMove(event: PointerEvent) {
  if (menuLongPressTimer === undefined) return;
  if (
    Math.hypot(
      event.clientX - menuLongPressOrigin.x,
      event.clientY - menuLongPressOrigin.y,
    ) > 10
  ) {
    clearMessageLongPress();
  }
}

function showDay(message: LocalThreadMessage, index: number): boolean {
  if (!message.created_at) return false;
  if (index === 0) return Boolean(messageDayLabel(message.created_at));
  const previous = messages.value[index - 1];
  return !previous?.created_at || !isSameMessageDay(previous.created_at, message.created_at);
}

onMounted(() => {
  void loadThreads();
  void loadProfile();
  connectPrefEvents();
});
</script>

<template>
  <div class="local-shell flex h-full min-h-0 flex-col">
    <PageHeader :title="t('local.title')">
      <template #actions>
        <AppButton
          variant="primary"
          class="min-h-11 lg:min-h-control-lg"
          :loading="creatingThread"
          :disabled="creatingThread || loadingThreads"
          @click="createThread"
        >{{ t("local.new") }}</AppButton>
        <IconButton
          icon="refresh"
          class="hidden h-10 w-10 lg:inline-grid"
          :label="t('common.refresh')"
          :disabled="loadingThreads"
          @click="refreshThreads"
        />
        <IconButton
          icon="more"
          class="h-11 w-11 lg:h-10 lg:w-10 lg:inline-grid"
          :label="t('local.threadActions')"
          :disabled="!activeThread || loadingThreads"
          aria-haspopup="menu"
          :aria-expanded="threadMenuOpen"
          @click="openThreadMenu"
        />
      </template>
    </PageHeader>

    <div class="chat-stage flex min-h-0 flex-1 overflow-hidden">
      <aside class="local-thread-sidebar hidden shrink-0 flex-col border-r border-line/55 bg-panel/95 backdrop-blur-xl lg:flex">
        <LocalThreadList
          :threads="threads"
          :active-id="activeThreadId"
          :loading="loadingThreads"
          allow-delete
          @select="selectThread"
          @delete="removeThread"
          @rename="renameThreadFromList"
          @collect="openCollection(null, $event)"
          @pin="setThreadPinned"
          @reorder="saveThreadOrder"
          @reset-order="resetThreadOrder"
        />
      </aside>

      <section class="flex min-w-0 flex-1 flex-col">
        <div class="flex min-h-toolbar shrink-0 flex-wrap items-center gap-2 border-b border-line/55 bg-panel/95 px-3 py-2 backdrop-blur-xl sm:px-4">
          <div
            v-if="renamingThread && activeThread"
            class="flex min-w-0 flex-1 items-center gap-1.5 lg:hidden"
          >
            <input
              id="local-thread-rename"
              v-model="titleDraft"
              class="input !min-h-11 min-w-0 flex-1 !rounded-full font-semibold"
              :aria-label="t('local.renameThread')"
              @keydown="onRenameKeydown"
            />
            <AppButton
              variant="primary"
              class="!min-h-11 shrink-0"
              @click="finishRenameThread(true)"
            >{{ t("common.save") }}</AppButton>
            <IconButton
              icon="close"
              class="h-11 w-11 shrink-0"
              :label="t('common.cancel')"
              @click="finishRenameThread(false)"
            />
          </div>
          <button
            v-else
            ref="threadPicker"
            type="button"
            class="flex min-h-11 min-w-0 flex-1 items-center gap-2 rounded-full border border-line/70 bg-panel2/50 px-3 text-left transition-colors hover:bg-panel2 disabled:opacity-60 lg:hidden"
            :disabled="!threads.length || loadingThreads"
            :aria-label="t('local.title')"
            aria-haspopup="dialog"
            :aria-expanded="threadDrawerOpen"
            :aria-controls="threadDrawerOpen ? 'local-thread-drawer' : undefined"
            @click="openThreadDrawer"
          >
            <span class="min-w-0 flex-1 truncate text-body font-semibold text-fg">
              {{ loadingThreads ? t("common.loading") : activeThread ? activeThread.title : t("local.emptyThreads") }}
            </span>
            <span
              v-if="activeThread"
              class="shrink-0 text-meta tabular-nums text-muted"
            >{{ t("local.messageCount", { count: activeThread.message_count }) }}</span>
            <AppIcon name="chevron-down" :size="16" class="shrink-0 text-muted" />
          </button>
          <input
            v-if="activeThread"
            id="local-thread-title"
            v-model="titleDraft"
            class="input hidden !min-h-9 min-w-0 max-w-xs flex-1 !border-transparent !bg-transparent font-semibold hover:!border-line/60 focus:!border-accent focus:!bg-surface lg:block"
            :aria-label="t('local.title')"
            @blur="saveThreadTitle"
            @keydown="onThreadTitleKeydown"
          />
          <span v-if="activeThread" class="chip hidden lg:inline-flex">{{ t("local.messageCount", { count: activeThread.message_count }) }}</span>
          <input
            v-if="activeThread"
            id="local-search-input"
            ref="searchInput"
            v-model="searchQuery"
            :class="searchOpen ? 'block' : 'hidden lg:block'"
            class="input order-last !min-h-10 w-full basis-full !rounded-full !bg-panel2/50 lg:order-none lg:!min-h-9 lg:w-56 lg:basis-auto"
            type="search"
            :placeholder="t('local.searchPlaceholder')"
            :aria-label="t('local.searchPlaceholder')"
          />
          <IconButton
            v-if="activeThread && !renamingThread"
            ref="searchToggle"
            icon="search"
            class="h-11 w-11 shrink-0 lg:hidden"
            :label="searchOpen ? t('common.close') : t('local.searchPlaceholder')"
            :aria-expanded="searchOpen"
            aria-controls="local-search-input"
            @click="toggleSearch"
          />
          <AppButton
            v-if="activeThread"
            size="sm"
            class="ml-auto hidden lg:inline-flex"
            @click="removeThread(activeThread)"
          >{{ t("local.deleteThread") }}</AppButton>
        </div>

        <p
          v-if="error && !activeThread"
          class="mx-3 mt-3 break-words rounded-lg bg-danger/10 px-3 py-2 text-meta text-danger"
          role="alert"
        >{{ error }}</p>
        <div
          ref="scroller"
          class="min-h-0 flex-1 overflow-y-auto px-3 py-4 sm:px-5"
          @scroll.passive="onScrollerScroll"
          @load.capture="onMessageMediaLoad"
          @wheel.passive="onUserScrollIntent"
          @touchmove.passive="onUserScrollIntent"
          @pointerdown.passive="onUserScrollIntent"
          @keydown="onUserScrollIntent"
        >
          <p
            v-if="loadingThreads && !threads.length"
            class="py-8 text-center text-meta text-muted"
          >{{ t("common.loading") }}</p>
          <EmptyState
            v-else-if="!threads.length"
            :title="t('local.emptyThreads')"
            :hint="t('local.emptyThreadsHint')"
          >
            <AppButton variant="primary" :loading="creatingThread" :disabled="creatingThread || loadingThreads" @click="createThread">{{ t("local.new") }}</AppButton>
          </EmptyState>
          <p v-else-if="loadingMessages" class="text-meta text-muted">{{ t("common.loading") }}</p>
          <EmptyState
            v-else-if="!messages.length && searchQuery.trim()"
            :title="t('local.searchEmpty')"
            :hint="t('local.searchEmptyHint')"
          />
          <EmptyState
            v-else-if="!messages.length"
            :title="t('local.emptyMessages')"
            :hint="t('local.emptyMessagesHint')"
          />
          <div v-else class="local-workspace space-y-0.5">
            <input ref="editFileInput" type="file" multiple class="sr-only" @change="pickEditFiles" />
            <div v-if="hasMoreOlder && !searchQuery.trim()" class="flex justify-center py-2">
              <AppButton size="sm" :loading="loadingOlder" :disabled="loadingOlder" @click="loadOlderMessages">
                {{ loadingOlder ? t("local.loadingOlder") : t("local.loadOlder") }}
              </AppButton>
            </div>
            <p v-if="olderError" class="text-center text-meta text-danger" role="alert">
              {{ olderError }}
            </p>
            <template v-for="(message, index) in messages" :key="message.id">
              <ChatDateDivider
                v-if="showDay(message, index)"
                :label="messageDayLabel(message.created_at)"
                :sticky="false"
              />
              <div
                :id="`local-message-${message.id}`"
                tabindex="0"
                class="group flex gap-2 rounded-2xl py-0.5 outline-none focus-visible:ring-2 focus-visible:ring-focus/40"
                :class="message.origin === 'collection' ? 'justify-start' : 'justify-end'"
                @click.capture="onMessageClickCapture"
                @contextmenu.prevent="openMessageMenuAt($event, message)"
                @keydown="onMessageKeydown($event, message)"
                @pointerdown="onMessagePointerDown($event, message)"
                @pointermove="onMessagePointerMove"
                @pointerup="clearMessageLongPress"
                @pointercancel="clearMessageLongPress"
              >
                <div
                  class="local-bubble-column flex min-w-0 flex-col"
                  :class="message.origin === 'collection' ? 'items-start' : 'items-end'"
                >
                  <div
                    class="mb-1 flex items-center gap-1.5"
                    :class="message.origin === 'collection' ? 'justify-start' : 'justify-end'"
                  >
                    <div class="flex items-center gap-1.5 rounded-full border border-line/50 bg-panel/90 px-2 py-0.5 text-caption text-muted backdrop-blur-sm">
                      <span
                        v-if="message.origin === 'collection'"
                        class="chip min-h-0 px-1.5 py-0 text-caption text-accent"
                      >
                        {{ t("collect.badge") }}
                      </span>
                      <span class="max-w-[12rem] truncate font-medium text-fg2">{{ messageAuthor(message) }}</span>
                      <Avatar
                        :kind="message.origin === 'collection' ? 'guest' : 'profile'"
                        :id="message.author_user_id ?? profile?.id ?? 0"
                        :src="messageAvatarUrl(message)"
                        :name="messageAuthor(message)"
                        :size="22"
                      />
                    </div>
                    <button
                      type="button"
                      class="local-touch-more relative h-8 w-8 shrink-0 place-items-center rounded-full border border-line/50 bg-panel/90 text-muted shadow-depth-card backdrop-blur-sm transition-colors hover:bg-panel2 hover:text-fg after:absolute after:-inset-1.5 after:content-['']"
                      :aria-label="t('chat.messageActions')"
                      :title="t('chat.messageActions')"
                      aria-haspopup="menu"
                      :aria-expanded="messageMenuOpen && messageMenuTarget?.id === message.id"
                      @click.stop="openMessageMenuFromButton($event, message)"
                    >
                      <AppIcon name="more" :size="16" />
                    </button>
                  </div>
                  <div
                    class="max-w-full rounded-2xl border px-3.5 py-2.5 shadow-depth-card backdrop-blur-md"
                    :class="message.origin === 'collection' ? 'rounded-bl-lg border-line/70 bg-panel/95' : 'rounded-br-lg border-accent/30 bg-raised/95'"
                  >
                    <div
                      class="local-inline-actions mb-1 flex-wrap items-center gap-2 text-caption text-muted transition-opacity"
                      :class="message.origin === 'collection' ? 'justify-start' : 'justify-end'"
                    >
                      <button
                        type="button"
                        class="inline-grid h-6 w-6 place-items-center rounded-full hover:bg-panel2 hover:text-fg"
                        :aria-label="t('chat.messageActions')"
                        :title="t('chat.messageActions')"
                        aria-haspopup="menu"
                        :aria-expanded="messageMenuOpen && messageMenuTarget?.id === message.id"
                        @click.stop="openMessageMenuFromButton($event, message)"
                      >
                        <AppIcon name="more" :size="14" />
                      </button>
                      <button type="button" class="hover:text-accent" :aria-label="t('local.reply')" :title="t('local.reply')" @click="startReply(message)">{{ t("local.reply") }}</button>
                      <button type="button" class="hover:text-accent" :aria-label="t('local.edit')" :title="t('local.edit')" @click="startEdit(message)">{{ t("local.edit") }}</button>
                      <button type="button" class="hover:text-accent" :aria-label="t('chat.shareMessage')" :title="t('chat.shareMessage')" @click="share(message)">{{ t("chat.shareMessage") }}</button>
                      <button type="button" class="hover:text-danger" :aria-label="t('local.deleteMessage')" @click="removeMessage(message)">×</button>
                    </div>
                    <button
                      v-if="message.reply_to_id"
                      type="button"
                      class="mb-1.5 block w-full border-l-2 border-accent/60 pl-2 text-left text-meta text-fg2"
                      @click="jumpToMessage(message.reply_to_id)"
                    >
                      <span class="line-clamp-2 break-words">{{ replyPreview(message) }}</span>
                    </button>
                    <div v-if="editingId === message.id" class="space-y-2">
                      <textarea
                        v-model="editingText"
                        class="input min-h-[64px] w-full resize-y"
                        :aria-label="t('local.edit')"
                        @keydown="onEditKeydown($event, message)"
                        @paste="onEditPaste"
                      ></textarea>
                      <div v-if="editingFiles.length" class="flex flex-wrap gap-1.5">
                        <span
                          v-for="(file, index) in editingFiles"
                          :key="`${file.name}-${index}`"
                          class="inline-flex max-w-full items-center gap-1 rounded-full border border-line bg-panel px-2 py-0.5 text-caption"
                        >
                          <span class="min-w-0 truncate">{{ file.name }}</span>
                          <button type="button" class="text-muted hover:text-danger" :aria-label="t('local.removeFile')" @click="removeEditFile(index)">×</button>
                        </span>
                      </div>
                      <div class="flex flex-wrap items-center justify-end gap-2">
                        <button
                          type="button"
                          class="btn-ghost inline-flex min-h-9 items-center gap-1 px-2.5 text-meta"
                          :aria-label="t('local.addFiles')"
                          :title="t('local.addFiles')"
                          @click="editFileInput?.click()"
                        >+ {{ t("local.addFiles") }}</button>
                        <AppButton size="sm" @click="cancelEdit">{{ t("common.cancel") }}</AppButton>
                        <AppButton size="sm" variant="primary" :disabled="!editingText.trim() && !message.attachments.length && !editingFiles.length" @click="saveEdit(message)">{{ t("common.save") }}</AppButton>
                      </div>
                    </div>
                    <ClampedText
                      v-else-if="message.text"
                      :text="message.text"
                      :lines="6"
                      :query="searchQuery"
                      :default-expanded="expandedMessageIds.has(message.id)"
                      @expanded="setMessageExpanded(message.id, $event)"
                    />
                    <div
                      v-if="message.attachments.length"
                      :id="`local-media-${message.id}`"
                      class="space-y-2"
                      :class="message.text || editingId === message.id ? 'mt-2' : ''"
                    >
                      <template v-for="attachment in message.attachments" :key="attachment.id">
                        <div
                          v-if="isImage(attachment.mime) && isAttachmentVisible(message, attachment)"
                          class="relative overflow-hidden rounded-xl border border-line/50"
                        >
                          <MaskedImage
                            :src="attachment.thumb_url || attachment.url"
                            :href="attachment.url"
                            :alt="attachment.file_name || ''"
                            :img-class="
                              hasCollapsibleImages(message) &&
                              !isMediaExpanded(message.id) &&
                              isFirstImage(message, attachment)
                                ? 'local-message-media local-message-media--compact w-full object-cover'
                                : 'local-message-media w-full object-cover'
                            "
                          />
                          <a
                            :href="attachment.url"
                            :download="mediaDownloadName({ id: attachment.id, fileName: attachment.file_name, mime: attachment.mime })"
                            class="absolute right-2 top-2 z-10 inline-flex min-h-8 items-center rounded-full bg-black/60 px-3 text-caption text-white after:absolute after:-inset-1.5 after:content-['']"
                          >{{ t("local.download") }}</a>
                          <button
                            v-if="
                              isFirstImage(message, attachment) &&
                              hasCollapsibleImages(message) &&
                              !isMediaExpanded(message.id)
                            "
                            type="button"
                            class="absolute inset-x-0 bottom-0 z-10 flex min-h-11 items-center justify-between gap-2 bg-gradient-to-t from-black/80 via-black/45 to-transparent px-3 pb-1.5 pt-8 text-left text-caption text-white"
                            aria-expanded="false"
                            :aria-controls="`local-media-${message.id}`"
                            @click.stop="toggleMessageMedia(message.id)"
                          >
                            <span class="font-medium">{{ t("local.moreImages", { count: imageAttachments(message).length - 1 }) }}</span>
                            <span class="inline-flex shrink-0 items-center gap-1 rounded-full bg-black/55 px-2.5 py-1">
                              {{ t("local.expandImages") }}
                              <AppIcon name="chevron-down" :size="13" />
                            </span>
                          </button>
                        </div>
                        <a
                          v-else-if="!isImage(attachment.mime)"
                          :href="attachment.url"
                          :download="mediaDownloadName({ id: attachment.id, fileName: attachment.file_name, mime: attachment.mime })"
                          class="flex items-center gap-2 rounded-xl border border-line/50 bg-panel/80 px-2.5 py-2 text-meta transition-colors hover:border-accent/40"
                        >
                          <span class="min-w-0 flex-1 truncate">{{ attachment.file_name || t('local.attachment') }}</span>
                          <span class="shrink-0 text-muted">{{ formatSize(attachment.size_bytes) }}</span>
                          <span class="shrink-0 text-accent">{{ t("local.download") }}</span>
                        </a>
                      </template>
                      <button
                        v-if="hasCollapsibleImages(message) && isMediaExpanded(message.id)"
                        type="button"
                        class="inline-flex min-h-11 items-center gap-1 rounded-lg px-1 text-meta font-medium text-accent transition-colors hover:text-fg"
                        aria-expanded="true"
                        :aria-controls="`local-media-${message.id}`"
                        @click.stop="toggleMessageMedia(message.id)"
                      >
                        <span>{{ t("local.collapseImages") }}</span>
                        <AppIcon name="chevron-down" :size="14" class="rotate-180" />
                      </button>
                    </div>
                    <div class="mt-1 flex items-center justify-end gap-1.5 text-caption text-muted">
                      <span v-if="message.updated_at && message.updated_at !== message.created_at">{{ t("local.edited") }}</span>
                      <time :datetime="message.created_at || undefined">{{ message.created_at ? formatMessageTime(message.created_at) : "" }}</time>
                    </div>
                  </div>
                </div>
              </div>
            </template>
          </div>
          <button
            v-if="pendingNewMessages > 0"
            type="button"
            class="sticky bottom-2 mx-auto mt-2 flex min-h-9 items-center rounded-full border border-accent/40 bg-panel/95 px-4 text-meta font-medium text-accent shadow-depth-raised backdrop-blur-md transition-colors hover:bg-accent/10"
            @click="showPendingMessages"
          >
            {{ t("local.newSubmissions", { count: pendingNewMessages }) }}
          </button>
        </div>

        <div v-if="activeThread" class="local-composer shrink-0 border-t border-line/55 bg-panel/95 px-3 py-2 backdrop-blur-xl sm:px-5 lg:py-3">
          <div class="local-workspace w-full">
          <div v-if="replyTarget" class="mb-2 flex items-start gap-2 rounded-xl border-l-2 border-accent/60 bg-panel2 px-2.5 py-1.5 text-meta text-muted">
            <span class="line-clamp-2 min-w-0 flex-1 break-words">{{ t("local.replyingTo") }} {{ replyTarget.text || t("local.attachment") }}</span>
            <button type="button" class="shrink-0 hover:text-danger" :aria-label="t('local.cancelReply')" @click="cancelReply">×</button>
          </div>
          <div v-if="files.length" class="mb-2 flex flex-wrap gap-1.5">
            <span
              v-for="(file, index) in files"
              :key="`${file.name}-${index}`"
              class="inline-flex max-w-full items-center gap-1 rounded-full border border-line bg-panel2 px-2 py-1 text-meta"
            >
              <span class="min-w-0 truncate">{{ file.name }}</span>
              <button type="button" class="text-muted hover:text-danger" :aria-label="t('local.removeFile')" @click="removeFile(index)">×</button>
            </span>
          </div>
          <div class="flex items-end gap-2 rounded-2xl border border-line/60 bg-panel2/90 p-1.5">
            <input ref="fileInput" type="file" multiple class="sr-only" @change="pickFiles" />
            <button
              type="button"
              class="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-lg text-muted transition-colors hover:bg-panel hover:text-fg lg:h-10 lg:w-10"
              :aria-label="t('local.addFiles')"
              :title="t('local.addFiles')"
              @click="fileInput?.click()"
            >+</button>
            <textarea
              v-model="text"
              class="min-h-[44px] flex-1 resize-none border-0 bg-transparent px-1 py-2.5 text-body text-fg outline-none placeholder:text-muted/70 lg:min-h-[40px]"
              rows="1"
              :placeholder="composerPlaceholder"
              :aria-label="composerPlaceholder"
              @keydown="onComposerKeydown"
              @paste="onComposerPaste"
            ></textarea>
            <AppButton variant="primary" class="!min-h-11 !rounded-full !px-4 lg:!min-h-10" :disabled="sending" :loading="sending" @click="send">{{ t("local.send") }}</AppButton>
          </div>
          <p v-if="error" class="mt-2 break-words text-meta text-danger" role="alert">{{ error }}</p>
          </div>
        </div>
      </section>
    </div>

    <MessageContextMenu
      :open="messageMenuOpen"
      :x="messageMenuX"
      :y="messageMenuY"
      :label="t('chat.messageActions')"
      :items="messageMenuItems"
      @select="onMessageMenuSelect"
      @close="closeMessageMenu"
    />

    <MessageContextMenu
      :open="threadMenuOpen"
      :x="threadMenuX"
      :y="threadMenuY"
      :label="t('local.threadActions')"
      :items="threadMenuItems"
      @select="onThreadMenuSelect"
      @close="closeThreadMenu"
    />

    <Teleport to="body">
      <Transition name="local-thread-drawer">
        <div
          v-if="threadDrawerOpen"
          class="fixed inset-0 z-modal lg:hidden"
          role="presentation"
        >
          <button
            type="button"
            class="absolute inset-0 bg-black/55 backdrop-blur-[1px]"
            :aria-label="t('common.close')"
            @click="closeThreadDrawer"
          />
          <aside
            id="local-thread-drawer"
            ref="threadDrawerPanel"
            tabindex="-1"
            class="local-thread-drawer-panel safe-top safe-bottom safe-left relative flex w-80 max-w-[86vw] flex-col border-r border-line bg-panel shadow-2xl outline-none"
            role="dialog"
            aria-modal="true"
            :aria-label="t('local.title')"
            @keydown="onThreadDrawerKeydown"
          >
            <div class="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-line px-4">
              <h2 class="min-w-0 flex-1 truncate text-heading font-semibold text-fg">
                {{ t("local.title") }}
              </h2>
              <IconButton
                icon="close"
                class="h-11 w-11 shrink-0"
                :label="t('common.close')"
                @click="closeThreadDrawer"
              />
            </div>
            <LocalThreadList
              :threads="threads"
              :active-id="activeThreadId"
              :loading="loadingThreads"
              @select="selectThread"
              @rename="renameThreadFromList"
              @collect="openCollection(null, $event)"
              @pin="setThreadPinned"
              @reorder="saveThreadOrder"
              @reset-order="resetThreadOrder"
            >
              <template #empty-action>
                <AppButton variant="primary" :loading="creatingThread" :disabled="creatingThread || loadingThreads" @click="createThread">{{ t("local.new") }}</AppButton>
              </template>
            </LocalThreadList>
          </aside>
        </div>
      </Transition>
    </Teleport>

    <Teleport to="body">
      <div
        v-if="shareMessage"
        class="viewport-height safe-overlay fixed inset-0 z-[75] flex items-center justify-center bg-black/55 backdrop-blur-sm"
        role="dialog"
        aria-modal="true"
        :aria-label="t('chat.shareMessage')"
        @click.self="closeShare"
        @keydown="onShareKeydown"
      >
        <div class="max-h-full w-full max-w-md overflow-y-auto overscroll-contain rounded-3xl border border-line/60 bg-panel/95 p-4 shadow-depth-overlay backdrop-blur-xl sm:p-5">
          <header class="flex items-center justify-between gap-2">
            <h2 class="text-title font-semibold">{{ t("chat.shareMessage") }}</h2>
            <button
              ref="shareClose"
              type="button"
              class="inline-grid h-11 w-11 place-items-center rounded-full text-muted transition-colors hover:bg-panel2 hover:text-fg lg:h-8 lg:w-8"
              :aria-label="t('common.close')"
              @click="closeShare"
            >✕</button>
          </header>
          <p class="mt-2 line-clamp-2 text-meta text-muted">
            {{ shareMessage.text || t("local.attachment") }}
          </p>
          <div class="local-share-form mt-4">
            <ShareLinkPanel scope-type="local_message" :scope-id="shareMessage.id" />
          </div>
        </div>
      </div>
    </Teleport>

    <Teleport to="body">
      <div
        v-if="collectionThread"
        class="viewport-height safe-overlay fixed inset-0 z-[75] flex items-center justify-center bg-black/55 backdrop-blur-sm"
        role="dialog"
        aria-modal="true"
        :aria-label="t('collect.manage')"
        @click.self="closeCollection"
        @keydown="onCollectionKeydown"
      >
        <div class="max-h-full w-full max-w-lg overflow-y-auto overscroll-contain rounded-3xl border border-line/60 bg-panel/95 p-4 shadow-depth-overlay backdrop-blur-xl sm:p-5">
          <header class="flex items-center justify-between gap-2">
            <h2 class="text-title font-semibold">{{ t("collect.manage") }}</h2>
            <button
              ref="collectionClose"
              type="button"
              class="inline-grid h-11 w-11 place-items-center rounded-full text-muted transition-colors hover:bg-panel2 hover:text-fg lg:h-8 lg:w-8"
              :aria-label="t('common.close')"
              @click="closeCollection"
            >✕</button>
          </header>
          <p class="mt-2 line-clamp-2 text-meta text-muted">
            {{ t("collect.threadLabel", { title: collectionThread.title }) }}
          </p>
          <div class="local-share-form mt-4">
            <CollectionLinkPanel :thread-id="collectionThread.id" />
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.chat-stage {
  background-color: rgb(var(--color-canvas));
}

.local-touch-more {
  display: inline-grid;
}

.local-inline-actions {
  display: none;
}

.local-thread-drawer-panel {
  height: 100%;
  height: 100dvh;
  overscroll-behavior: contain;
}

.local-shell :deep(.local-message-media) {
  max-height: min(54vh, 22rem);
}

@supports (height: 100dvh) {
  .local-shell :deep(.local-message-media) {
    max-height: min(54dvh, 22rem);
  }
}

@media (min-width: 1024px) {
  .local-shell :deep(.local-message-media) {
    max-height: 18rem;
  }
}

.local-shell :deep(.local-message-media--compact) {
  max-height: min(34vh, 15rem);
}

@supports (height: 100dvh) {
  .local-shell :deep(.local-message-media--compact) {
    max-height: min(34dvh, 15rem);
  }
}

@media (min-width: 1024px) {
  .local-shell :deep(.local-message-media--compact) {
    max-height: 15rem;
  }
}

.local-thread-drawer-enter-active,
.local-thread-drawer-leave-active {
  transition: opacity 150ms ease;
}

.local-thread-drawer-enter-from,
.local-thread-drawer-leave-to {
  opacity: 0;
}

.local-thread-drawer-enter-active .local-thread-drawer-panel,
.local-thread-drawer-leave-active .local-thread-drawer-panel {
  transition: transform 180ms cubic-bezier(0.32, 0.72, 0, 1);
}

.local-thread-drawer-enter-from .local-thread-drawer-panel,
.local-thread-drawer-leave-to .local-thread-drawer-panel {
  transform: translateX(-100%);
}

@media (min-width: 1024px) and (hover: hover) and (pointer: fine) {
  .local-touch-more {
    display: none;
  }

  .local-inline-actions {
    display: flex;
    opacity: 0;
  }

  .group:hover .local-inline-actions,
  .group:focus-within .local-inline-actions {
    opacity: 1;
  }
}

@media (max-width: 1023.98px) and (pointer: coarse) {
  .local-shell :where(input, textarea, select),
  .local-share-form :where(input, textarea, select) {
    font-size: 1rem;
  }
}

@media (prefers-reduced-motion: reduce) {
  .local-thread-drawer-enter-active,
  .local-thread-drawer-leave-active,
  .local-thread-drawer-enter-active .local-thread-drawer-panel,
  .local-thread-drawer-leave-active .local-thread-drawer-panel {
    transition: none;
  }

  .local-thread-drawer-enter-from .local-thread-drawer-panel,
  .local-thread-drawer-leave-to .local-thread-drawer-panel {
    transform: none;
  }
}
.local-workspace {
  width: 100%;
  max-width: 48rem;
  margin-inline: auto;
}

.local-bubble-column {
  max-width: min(88%, 44rem);
}

.local-thread-sidebar {
  width: 300px;
}

@media (max-width: 1279.98px) {
  .local-thread-sidebar {
    width: 248px;
  }
}

@media (min-width: 1600px) {
  .local-workspace {
    max-width: 56rem;
  }
  .local-bubble-column {
    max-width: min(88%, 52rem);
  }
  .local-thread-sidebar {
    width: 340px;
  }
}

@media (min-width: 2200px) {
  .local-workspace {
    max-width: 64rem;
  }
  .local-bubble-column {
    max-width: min(88%, 60rem);
  }
  .local-thread-sidebar {
    width: 380px;
  }
}
</style>
