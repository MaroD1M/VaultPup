<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import {
  api,
  type LocalThread,
  type LocalThreadMessage,
} from "../lib/api";
import { confirmDialog } from "../lib/confirm";
import { useI18n } from "../lib/i18n";
import ChatDateDivider from "../components/chat/ChatDateDivider.vue";
import ShareLinkPanel from "../components/ShareLinkPanel.vue";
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
import { copyTextToClipboard } from "../lib/clipboard";
import { showToast } from "../lib/toast";

const { t } = useI18n();
const { profile, loadProfile } = useProfile();
const threads = ref<LocalThread[]>([]);
const activeThreadId = ref<number | null>(null);
const messages = ref<LocalThreadMessage[]>([]);
const loadingThreads = ref(true);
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
const editFileInput = ref<HTMLInputElement | null>(null);
let searchTimer: ReturnType<typeof setTimeout> | null = null;
const fileInput = ref<HTMLInputElement | null>(null);
const scroller = ref<HTMLElement | null>(null);
const shareMessage = ref<LocalThreadMessage | null>(null);
const shareClose = ref<HTMLButtonElement | null>(null);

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

watch(activeThread, (thread) => {
  titleDraft.value = thread?.title ?? "";
}, { immediate: true });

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

function messageAuthor(message: LocalThreadMessage): string {
  return (
    message.author_display_name ||
    message.author ||
    profile.value?.display_name ||
    profile.value?.username ||
    t("common.unknown")
  );
}

function messageAvatarUrl(message: LocalThreadMessage): string | null {
  return message.author_avatar_url || profile.value?.avatar_url || null;
}

async function loadThreads() {
  loadingThreads.value = true;
  try {
    const result = await api.listLocalThreads();
    threads.value = result.items;
    if (!activeThreadId.value && threads.value.length) {
      await selectThread(threads.value[0].id);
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

async function loadMessages(threadId: number, keyword = searchQuery.value) {
  const seq = ++messagesSeq;
  loadingMessages.value = true;
  error.value = "";
  olderError.value = "";
  try {
    const result = await api.listLocalThreadMessages(threadId, keyword, null);
    if (seq !== messagesSeq || activeThreadId.value !== threadId) return;
    messages.value = result.items || [];
    hasMoreOlder.value = Boolean(result.has_more) && !keyword.trim();
    olderCursor.value = result.next_cursor ?? null;
    if (!keyword.trim()) {
      await nextTick();
      scroller.value?.scrollTo({ top: scroller.value.scrollHeight });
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
  } catch (e) {
    if (seq === messagesSeq) {
      olderError.value = (e as Error).message || t("local.loadOlderFailed");
    }
  } finally {
    if (seq === messagesSeq) loadingOlder.value = false;
  }
}

async function selectThread(id: number) {
  activeThreadId.value = id;
  suppressSearchWatch = true;
  searchQuery.value = "";
  suppressSearchWatch = false;
  replyTarget.value = null;
  editingId.value = null;
  olderError.value = "";
  await loadMessages(id, "");
}

watch(
  searchQuery,
  (value) => {
    if (suppressSearchWatch) return;
    if (searchTimer) clearTimeout(searchTimer);
    const threadId = activeThreadId.value;
    if (!threadId) return;
    searchTimer = setTimeout(() => {
      searchTimer = null;
      void loadMessages(threadId, value);
    }, 250);
  },
  { flush: "sync" },
);

onBeforeUnmount(() => {
  if (searchTimer) clearTimeout(searchTimer);
  clearMessageLongPress();
  window.clearTimeout(suppressMessageClickTimer);
});

async function createThread() {
  try {
    const thread = await api.createLocalThread(t("local.defaultTitle"));
    threads.value.unshift(thread);
    activeThreadId.value = thread.id;
    titleDraft.value = thread.title;
    messages.value = [];
    await nextTick();
    document.getElementById("local-thread-title")?.focus();
  } catch (e) {
    error.value = (e as Error).message || t("local.createFailed");
  }
}

async function saveThreadTitle() {
  const thread = activeThread.value;
  if (!thread) return;
  const title = titleDraft.value.trim();
  if (!title || title === thread.title) {
    titleDraft.value = thread.title;
    return;
  }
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

async function removeThread(thread: LocalThread) {
  const ok = await confirmDialog({
    message: t("local.deleteThreadConfirm", { title: thread.title }),
    danger: true,
  });
  if (!ok) return;
  try {
    await api.deleteLocalThread(thread.id);
    threads.value = threads.value.filter((item) => item.id !== thread.id);
    if (activeThreadId.value === thread.id) {
      activeThreadId.value = threads.value[0]?.id ?? null;
      messages.value = [];
      if (activeThreadId.value) await loadMessages(activeThreadId.value);
    }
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
    if (activeThreadId.value === threadId) {
      if (!searchQuery.value.trim()) messages.value.push(message);
      text.value = "";
      files.value = [];
      replyTarget.value = null;
    }
    const thread = threads.value.find((item) => item.id === threadId);
    if (thread) {
      thread.message_count += 1;
      thread.last_message_at = message.created_at;
      thread.updated_at = message.created_at;
    }
    if (activeThreadId.value === threadId) {
      await nextTick();
      scroller.value?.scrollTo({ top: scroller.value.scrollHeight, behavior: "smooth" });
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
  element?.scrollIntoView({ behavior: "smooth", block: "center" });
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
  try {
    let updated = await api.updateLocalThreadMessage(message.id, editingText.value);
    if (editingFiles.value.length) {
      updated = await api.addLocalThreadMessageFiles(message.id, editingFiles.value);
    }
    const index = messages.value.findIndex((item) => item.id === message.id);
    if (index >= 0) messages.value[index] = updated;
    cancelEdit();
  } catch (e) {
    error.value = (e as Error).message || t("local.editFailed");
  }
}

async function removeMessage(message: LocalThreadMessage) {
  const ok = await confirmDialog({ message: t("local.deleteMessageConfirm"), danger: true });
  if (!ok) return;
  try {
    await api.deleteLocalThreadMessage(message.id);
    messages.value = messages.value.filter((item) => item.id !== message.id);
    const thread = threads.value.find((item) => item.id === message.thread_id);
    if (thread && thread.message_count > 0) thread.message_count -= 1;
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
});
</script>

<template>
  <div class="flex h-full min-h-0 flex-col">
    <PageHeader :title="t('local.title')">
      <template #actions>
        <AppButton variant="primary" @click="createThread">{{ t("local.new") }}</AppButton>
        <IconButton
          icon="refresh"
          :label="t('common.refresh')"
          :disabled="loadingThreads"
          @click="loadThreads"
        />
      </template>
    </PageHeader>

    <div class="chat-stage flex min-h-0 flex-1 overflow-hidden">
      <aside class="hidden w-[300px] shrink-0 flex-col border-r border-line/55 bg-panel/95 backdrop-blur-xl md:flex">
        <div class="flex-1 overflow-y-auto p-2">
          <p v-if="loadingThreads" class="px-2 py-3 text-meta text-muted">{{ t("common.loading") }}</p>
          <EmptyState
            v-else-if="!threads.length"
            :title="t('local.emptyThreads')"
            :hint="t('local.emptyThreadsHint')"
            class="m-2"
          />
          <div
            v-for="thread in threads"
            :key="thread.id"
            class="group relative mb-1 flex w-full items-start gap-2 rounded-xl px-2.5 py-2 transition-colors"
            :class="thread.id === activeThreadId ? 'bg-panel2/90 text-fg shadow-[inset_0_0_0_1px_rgb(var(--color-line)/0.6)]' : 'text-fg2 hover:bg-panel2/60'"
          >
            <span
              v-if="thread.id === activeThreadId"
              class="absolute left-0 top-1/2 h-6 w-[3px] -translate-y-1/2 rounded-r-full bg-accent"
              aria-hidden="true"
            ></span>
            <button
              type="button"
              class="flex min-w-0 flex-1 items-start gap-2.5 text-left"
              @click="selectThread(thread.id)"
            >
              <span class="mt-0.5 grid h-10 w-10 shrink-0 place-items-center rounded-full border border-line/50 bg-accent/10 text-meta font-semibold text-accent">
                {{ (thread.title || "?").slice(0, 1).toUpperCase() }}
              </span>
              <span class="min-w-0 flex-1">
                <span class="flex items-center justify-between gap-2">
                  <span class="truncate text-compact font-semibold leading-5">{{ thread.title }}</span>
                  <span class="shrink-0 text-micro tabular-nums text-muted/80">{{ thread.last_message_at ? formatMessageTime(thread.last_message_at) : "" }}</span>
                </span>
                <span class="mt-0.5 block truncate text-meta text-muted">
                  {{ t("local.messageCount", { count: thread.message_count }) }}
                </span>
              </span>
            </button>
            <button
              type="button"
              class="shrink-0 rounded-full p-1 text-muted opacity-100 transition-opacity hover:bg-danger/10 hover:text-danger md:opacity-0 md:group-hover:opacity-100"
              :aria-label="t('local.deleteThread')"
              @click.stop="removeThread(thread)"
            >×</button>
          </div>
        </div>
      </aside>

      <section class="flex min-w-0 flex-1 flex-col">
        <div class="flex min-h-toolbar shrink-0 flex-wrap items-center gap-2 border-b border-line/55 bg-panel/95 px-3 py-2 backdrop-blur-xl sm:px-4">
          <select
            v-if="threads.length"
            class="input !min-h-9 w-full !rounded-full md:hidden"
            :value="activeThreadId ?? ''"
            :aria-label="t('local.title')"
            @change="selectThread(Number(($event.target as HTMLSelectElement).value))"
          >
            <option v-for="thread in threads" :key="thread.id" :value="thread.id">{{ thread.title }}</option>
          </select>
          <input
            v-if="activeThread"
            id="local-thread-title"
            v-model="titleDraft"
            class="input !min-h-9 min-w-0 max-w-xs flex-1 !border-transparent !bg-transparent font-semibold hover:!border-line/60 focus:!border-accent focus:!bg-surface"
            :aria-label="t('local.title')"
            @blur="saveThreadTitle"
            @keydown.enter.prevent="saveThreadTitle"
          />
          <span v-if="activeThread" class="chip">{{ t("local.messageCount", { count: activeThread.message_count }) }}</span>
          <input
            v-if="activeThread"
            v-model="searchQuery"
            class="input !min-h-9 w-full !rounded-full !bg-panel2/50 sm:w-56"
            type="search"
            :placeholder="t('local.searchPlaceholder')"
            :aria-label="t('local.searchPlaceholder')"
          />
          <AppButton
            v-if="activeThread"
            size="sm"
            class="ml-auto"
            @click="removeThread(activeThread)"
          >{{ t("local.deleteThread") }}</AppButton>
        </div>

        <p
          v-if="error && !activeThread"
          class="mx-3 mt-3 rounded-lg bg-danger/10 px-3 py-2 text-meta text-danger"
          role="alert"
        >{{ error }}</p>
        <div ref="scroller" class="min-h-0 flex-1 overflow-y-auto px-3 py-4 sm:px-5">
          <EmptyState
            v-if="!threads.length"
            :title="t('local.emptyThreads')"
            :hint="t('local.emptyThreadsHint')"
          >
            <AppButton variant="primary" @click="createThread">{{ t("local.new") }}</AppButton>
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
          <div v-else class="mx-auto max-w-3xl space-y-0.5">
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
              <ChatDateDivider v-if="showDay(message, index)" :label="messageDayLabel(message.created_at)" />
              <div
                :id="`local-message-${message.id}`"
                tabindex="0"
                class="group flex justify-end gap-2 rounded-2xl py-0.5 outline-none focus-visible:ring-2 focus-visible:ring-focus/40"
                @click.capture="onMessageClickCapture"
                @contextmenu.prevent="openMessageMenuAt($event, message)"
                @keydown="onMessageKeydown($event, message)"
                @pointerdown="onMessagePointerDown($event, message)"
                @pointermove="onMessagePointerMove"
                @pointerup="clearMessageLongPress"
                @pointercancel="clearMessageLongPress"
              >
                <div class="flex min-w-0 max-w-[min(88%,44rem)] flex-col items-end">
                  <div class="mb-1 flex items-center gap-1.5 rounded-full border border-line/50 bg-panel/90 px-2 py-0.5 text-caption text-muted backdrop-blur-sm">
                    <span class="max-w-[12rem] truncate font-medium text-fg2">{{ messageAuthor(message) }}</span>
                    <Avatar
                      kind="profile"
                      :id="message.author_user_id ?? profile?.id ?? 0"
                      :src="messageAvatarUrl(message)"
                      :name="messageAuthor(message)"
                      :size="22"
                    />
                  </div>
                  <div class="max-w-full rounded-2xl rounded-br-lg border border-accent/30 bg-raised/95 px-3.5 py-2.5 shadow-depth-card backdrop-blur-md">
                    <div class="mb-1 flex flex-wrap items-center justify-end gap-2 text-caption text-muted opacity-100 transition-opacity md:opacity-0 md:group-hover:opacity-100 md:group-focus-within:opacity-100">
                      <button
                        type="button"
                        class="inline-grid h-6 w-6 place-items-center rounded-full hover:bg-panel2 hover:text-fg"
                        :aria-label="t('chat.messageActions')"
                        :title="t('chat.messageActions')"
                        aria-haspopup="menu"
                        :aria-expanded="messageMenuOpen && messageMenuTarget?.id === message.id"
                        @click.stop="openMessageMenuFromButton($event, message)"
                      >
                        <AppIcon name="menu" :size="14" />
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
                        @keydown.ctrl.enter.prevent="saveEdit(message)"
                        @keydown.meta.enter.prevent="saveEdit(message)"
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
                    <p v-else-if="message.text" class="whitespace-pre-wrap break-words text-body">{{ message.text }}</p>
                    <div v-if="message.attachments.length" class="mt-2 space-y-2">
                      <template v-for="attachment in message.attachments" :key="attachment.id">
                        <div v-if="isImage(attachment.mime)" class="relative overflow-hidden rounded-xl border border-line/50">
                          <MaskedImage
                            :src="attachment.thumb_url || attachment.url"
                            :href="attachment.url"
                            :alt="attachment.file_name || ''"
                            img-class="max-h-72 w-full object-cover"
                          />
                          <a
                            :href="attachment.url"
                            :download="mediaDownloadName({ id: attachment.id, fileName: attachment.file_name, mime: attachment.mime })"
                            class="absolute right-1.5 top-1.5 z-10 inline-flex min-h-[30px] items-center rounded-full bg-black/60 px-2.5 text-caption text-white"
                          >{{ t("local.download") }}</a>
                        </div>
                        <a
                          v-else
                          :href="attachment.url"
                          :download="mediaDownloadName({ id: attachment.id, fileName: attachment.file_name, mime: attachment.mime })"
                          class="flex items-center gap-2 rounded-xl border border-line/50 bg-panel/80 px-2.5 py-2 text-meta transition-colors hover:border-accent/40"
                        >
                          <span class="min-w-0 flex-1 truncate">{{ attachment.file_name || t('local.attachment') }}</span>
                          <span class="shrink-0 text-muted">{{ formatSize(attachment.size_bytes) }}</span>
                          <span class="shrink-0 text-accent">{{ t("local.download") }}</span>
                        </a>
                      </template>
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
        </div>

        <div v-if="activeThread" class="shrink-0 border-t border-line/55 bg-panel/95 px-3 py-3 backdrop-blur-xl sm:px-5">
          <div class="mx-auto w-full max-w-3xl">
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
              class="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-lg text-muted transition-colors hover:bg-panel hover:text-fg"
              :aria-label="t('local.addFiles')"
              :title="t('local.addFiles')"
              @click="fileInput?.click()"
            >+</button>
            <textarea
              v-model="text"
              class="min-h-[40px] flex-1 resize-none border-0 bg-transparent px-1 py-2.5 text-body text-fg outline-none placeholder:text-muted/70"
              rows="1"
              :placeholder="t('local.placeholder')"
              :aria-label="t('local.placeholder')"
              @keydown.ctrl.enter.prevent="send"
              @keydown.meta.enter.prevent="send"
              @paste="onComposerPaste"
            ></textarea>
            <AppButton variant="primary" class="!min-h-10 !rounded-full !px-4" :disabled="sending" :loading="sending" @click="send">{{ t("local.send") }}</AppButton>
          </div>
          <p v-if="error" class="mt-2 text-meta text-danger" role="alert">{{ error }}</p>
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

    <Teleport to="body">
      <div
        v-if="shareMessage"
        class="fixed inset-0 z-[75] flex items-center justify-center bg-black/55 p-3 backdrop-blur-sm sm:p-6"
        role="dialog"
        aria-modal="true"
        :aria-label="t('chat.shareMessage')"
        @click.self="closeShare"
        @keydown="onShareKeydown"
      >
        <div class="w-full max-w-md rounded-3xl border border-line/60 bg-panel/95 p-4 shadow-depth-overlay backdrop-blur-xl sm:p-5">
          <header class="flex items-center justify-between gap-2">
            <h2 class="text-title font-semibold">{{ t("chat.shareMessage") }}</h2>
            <button
              ref="shareClose"
              type="button"
              class="inline-grid h-8 w-8 place-items-center rounded-full text-muted transition-colors hover:bg-panel2 hover:text-fg"
              :aria-label="t('common.close')"
              @click="closeShare"
            >✕</button>
          </header>
          <p class="mt-2 line-clamp-2 text-meta text-muted">
            {{ shareMessage.text || t("local.attachment") }}
          </p>
          <div class="mt-4">
            <ShareLinkPanel scope-type="local_message" :scope-id="shareMessage.id" />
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
</style>
