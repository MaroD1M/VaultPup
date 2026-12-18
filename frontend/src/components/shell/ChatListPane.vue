<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import { api, type SourceChat } from "../../lib/api";
import { useSourceChats } from "../../lib/chats";
import { moveId } from "../../lib/conversation-order";
import { contentTypeLabel, useI18n } from "../../lib/i18n";
import { showToast } from "../../lib/toast";
import { useLongPressMenu } from "../../lib/long-press-menu";
import AppIcon from "../ui/AppIcon.vue";
import IconButton from "../ui/IconButton.vue";
import Avatar from "../Avatar.vue";
import MessageContextMenu from "../chat/MessageContextMenu.vue";

interface ChatRow extends SourceChat {
  preview: string;
  timeLabel: string;
  countLabel: string;
}

interface MenuAction {
  id: string;
  label: string;
  destructive?: boolean;
  disabled?: boolean;
  dividerBefore?: boolean;
}

const route = useRoute();
const { t, locale } = useI18n();
const { chats, loading, initialLoading, failed, refreshSourceChats, ensureSourceChats } = useSourceChats();
const query = ref("");

const menuOpen = ref(false);
const menuX = ref(0);
const menuY = ref(0);
const menuTarget = ref<ChatRow | null>(null);
const menuTrigger = ref<HTMLElement | null>(null);
const draggingId = ref<number | null>(null);
const dragOverId = ref<number | null>(null);
const dragOverAfter = ref(false);
const listEl = ref<HTMLElement | null>(null);
const announcement = ref("");
const longPressChat = ref<ChatRow | null>(null);
const longPress = useLongPressMenu((x, y, trigger) => {
  if (longPressChat.value) openMenu(longPressChat.value, x, y, trigger);
});

function onRowPointerDown(event: PointerEvent, chat: ChatRow) {
  longPressChat.value = chat;
  longPress.onPointerDown(event);
}

function chatPreview(chat: SourceChat): string {
  const body = (chat.last_caption || chat.last_text || "").replace(/\s+/g, " ").trim();
  if (body) return body;
  const type = (chat.last_content_type || "").trim().toLowerCase();
  if (!type || type === "text") return "";
  return contentTypeLabel(type);
}

function chatTime(chat: SourceChat): string {
  if (!chat.last_date) return "";
  const date = new Date(chat.last_date);
  if (Number.isNaN(date.getTime())) return "";
  const now = new Date();
  try {
    if (date.toDateString() === now.toDateString()) {
      return new Intl.DateTimeFormat(locale.value, {
        hour: "2-digit",
        minute: "2-digit",
      }).format(date);
    }
    if (date.getFullYear() === now.getFullYear()) {
      return new Intl.DateTimeFormat(locale.value, {
        month: "short",
        day: "numeric",
      }).format(date);
    }
    return new Intl.DateTimeFormat(locale.value, {
      year: "numeric",
      month: "short",
      day: "numeric",
    }).format(date);
  } catch {
    return "";
  }
}

function formatCount(value: number): string {
  if (!Number.isFinite(value) || value < 0) return "0";
  if (value < 1000) return String(value);
  try {
    return new Intl.NumberFormat(locale.value, {
      notation: "compact",
      maximumFractionDigits: 1,
    }).format(value);
  } catch {
    return String(value);
  }
}

const rows = computed<ChatRow[]>(() => {
  const keyword = query.value.trim().toLowerCase();
  return chats.value
    .map((chat) => ({
      ...chat,
      preview: chatPreview(chat),
      timeLabel: chatTime(chat),
      countLabel: formatCount(chat.message_count),
    }))
    .filter((chat) => {
      if (!keyword) return true;
      return (
        chat.title.toLowerCase().includes(keyword) ||
        (chat.username || "").toLowerCase().includes(keyword) ||
        chat.preview.toLowerCase().includes(keyword)
      );
    });
});

const totalMessages = computed(() =>
  chats.value.reduce((sum, chat) => sum + (chat.message_count || 0), 0),
);

const menuItems = computed<MenuAction[]>(() => {
  const chat = menuTarget.value;
  if (!chat) return [];
  const pinned = Boolean(chat.pinned);
  const ids = chats.value
    .filter((item) => Boolean(item.pinned) === pinned)
    .map((item) => item.tg_chat_id);
  const index = ids.indexOf(chat.tg_chat_id);
  const searching = Boolean(query.value.trim());
  return [
    { id: "pin", label: pinned ? t("conversation.unpin") : t("conversation.pin") },
    {
      id: "up",
      label: t("conversation.moveUp"),
      disabled: searching || index <= 0,
    },
    {
      id: "down",
      label: t("conversation.moveDown"),
      disabled: searching || index < 0 || index >= ids.length - 1,
    },
    {
      id: "reset",
      label: t("conversation.resetOrder"),
      dividerBefore: true,
    },
  ];
});

function chatActive(chat: SourceChat): boolean {
  return route.name === "chat" && route.params.id === String(chat.tg_chat_id);
}

function loadChats() {
  return refreshSourceChats();
}

function openMenu(chat: ChatRow, x: number, y: number, trigger: HTMLElement | null) {
  menuTarget.value = chat;
  menuTrigger.value = trigger;
  menuX.value = x;
  menuY.value = y;
  menuOpen.value = true;
}

function openContextMenu(event: MouseEvent, chat: ChatRow) {
  event.preventDefault();
  event.stopPropagation();
  openMenu(chat, event.clientX, event.clientY, event.currentTarget as HTMLElement | null);
}

function onRowKeydown(event: KeyboardEvent, chat: ChatRow) {
  if (event.key !== "ContextMenu" && !(event.shiftKey && event.key === "F10")) return;
  event.preventDefault();
  const target = event.currentTarget as HTMLElement | null;
  const rect = target?.getBoundingClientRect();
  openMenu(chat, rect ? rect.right - 8 : 12, rect ? rect.bottom : 12, target);
}

function closeMenu(reason: "escape" | "outside" | "select" | "viewport" = "outside") {
  const trigger = menuTrigger.value;
  menuOpen.value = false;
  menuTarget.value = null;
  menuTrigger.value = null;
  if ((reason === "escape" || reason === "select") && trigger) {
    void nextTick(() => trigger.focus());
  }
}

async function setPinned(chat: ChatRow, pinned: boolean) {
  try {
    await api.setConversationPinned("source", chat.tg_chat_id, pinned);
    await refreshSourceChats();
  } catch {
    showToast(t("conversation.pinFailed"), "error");
  }
}

async function saveOrder(ids: number[], pinned: boolean, title: string) {
  try {
    await api.setConversationOrder("source", ids, pinned);
    announcement.value = t("conversation.orderSaved", { title });
  } catch {
    showToast(t("conversation.orderFailed"), "error");
  } finally {
    await refreshSourceChats();
  }
}

async function resetOrder() {
  try {
    await api.resetConversationOrder("source");
    await refreshSourceChats();
  } catch {
    showToast(t("conversation.orderFailed"), "error");
  }
}

async function onMenuSelect(id: string) {
  const chat = menuTarget.value;
  if (!chat) return;
  closeMenu("select");
  if (id === "pin") {
    await setPinned(chat, !chat.pinned);
  } else if (id === "reset") {
    await resetOrder();
  } else if (id === "up" || id === "down") {
    const pinned = Boolean(chat.pinned);
    const ids = chats.value
      .filter((item) => Boolean(item.pinned) === pinned)
      .map((item) => item.tg_chat_id);
    const next = moveId(ids, chat.tg_chat_id, id === "up" ? -1 : 1);
    if (next) await saveOrder(next, pinned, chat.title);
  }
}

function onDragKeydown(event: KeyboardEvent) {
  if (event.key !== "Escape") return;
  event.preventDefault();
  draggingId.value = null;
  dragOverId.value = null;
  dragOverAfter.value = false;
}

function canDrag(): boolean {
  return !query.value.trim();
}

function onDragStart(event: DragEvent, chat: ChatRow) {
  if (!canDrag()) {
    event.preventDefault();
    return;
  }
  draggingId.value = chat.tg_chat_id;
  dragOverId.value = null;
  dragOverAfter.value = false;
  window.addEventListener("keydown", onDragKeydown);
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", String(chat.tg_chat_id));
  }
}

function onDragOver(event: DragEvent, chat: ChatRow) {
  const sourceId = draggingId.value;
  if (sourceId == null || !canDrag()) return;
  const source = chats.value.find((item) => item.tg_chat_id === sourceId);
  if (!source || Boolean(source.pinned) !== Boolean(chat.pinned)) return;
  event.preventDefault();
  if (event.dataTransfer) event.dataTransfer.dropEffect = "move";
  const rect = (event.currentTarget as HTMLElement).getBoundingClientRect();
  dragOverAfter.value = event.clientY > rect.top + rect.height / 2;
  if (dragOverId.value !== chat.tg_chat_id) dragOverId.value = chat.tg_chat_id;
  const scroller = listEl.value;
  if (scroller) {
    const box = scroller.getBoundingClientRect();
    if (event.clientY < box.top + 44) scroller.scrollTop -= 14;
    else if (event.clientY > box.bottom - 44) scroller.scrollTop += 14;
  }
}

async function onDrop(event: DragEvent, chat: ChatRow) {
  event.preventDefault();
  const sourceId = draggingId.value;
  const after = dragOverAfter.value;
  draggingId.value = null;
  dragOverId.value = null;
  dragOverAfter.value = false;
  window.removeEventListener("keydown", onDragKeydown);
  if (sourceId == null || sourceId === chat.tg_chat_id) return;
  const pinned = Boolean(chat.pinned);
  const ids = rows.value
    .filter((item) => Boolean(item.pinned) === pinned)
    .map((item) => item.tg_chat_id);
  const from = ids.indexOf(sourceId);
  if (from < 0 || !ids.includes(chat.tg_chat_id)) return;
  const next = [...ids];
  next.splice(from, 1);
  const targetIndex = next.indexOf(chat.tg_chat_id);
  if (targetIndex < 0) return;
  next.splice(targetIndex + (after ? 1 : 0), 0, sourceId);
  await saveOrder(next, pinned, chat.title);
}

function onDragEnd() {
  draggingId.value = null;
  dragOverId.value = null;
  dragOverAfter.value = false;
  window.removeEventListener("keydown", onDragKeydown);
}

function rowClass(chat: ChatRow, index: number) {
  return {
    "chat-row-active": chatActive(chat),
    "chat-row-pinned": Boolean(chat.pinned),
    "chat-row-dragging": draggingId.value === chat.tg_chat_id,
    "chat-row-drag-over": dragOverId.value === chat.tg_chat_id && draggingId.value !== chat.tg_chat_id && !dragOverAfter.value,
    "chat-row-drag-after": dragOverId.value === chat.tg_chat_id && draggingId.value !== chat.tg_chat_id && dragOverAfter.value,
    "chat-row-section-start":
      index > 0 && Boolean(rows.value[index - 1]?.pinned) && !chat.pinned,
  };
}

onMounted(() => {
  void ensureSourceChats(0);
});

onBeforeUnmount(() => {
  draggingId.value = null;
  dragOverId.value = null;
  window.removeEventListener("keydown", onDragKeydown);
});
</script>

<template>
  <div class="flex h-full w-full flex-col bg-panel/70 backdrop-blur-xl">
    <header class="flex min-h-toolbar shrink-0 items-center justify-between gap-2 px-3 py-2">
      <h2 class="text-title font-semibold tracking-[-0.015em] text-fg">
        {{ t("shell.conversations") }}
      </h2>
      <IconButton
        icon="refresh"
        :label="t('shell.refreshChats')"
        :size="16"
        :disabled="loading"
        @click="loadChats"
      />
    </header>

    <div class="shrink-0 px-3 pb-2">
      <div class="relative">
        <AppIcon
          name="search"
          :size="15"
          class="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted/70"
        />
        <input
          v-model="query"
          type="search"
          class="input !min-h-[38px] !rounded-full !bg-panel2/60 !py-1.5 pl-9 text-compact"
          :placeholder="t('shell.searchChats')"
          :aria-label="t('shell.searchChats')"
        />
      </div>
    </div>

    <div ref="listEl" class="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
      <router-link
        to="/messages"
        class="chat-row"
        :class="route.name === 'messages' ? 'chat-row-active' : ''"
        :aria-current="route.name === 'messages' ? 'page' : undefined"
        active-class=""
        exact-active-class=""
      >
        <span class="chat-row-indicator" aria-hidden="true" />
        <span class="grid h-10 w-10 shrink-0 place-items-center rounded-full border border-line/60 bg-panel2 text-muted">
          <AppIcon name="inbox" :size="18" />
        </span>
        <span class="chat-row-main">
          <span class="chat-row-title">{{ t("shell.allMessages") }}</span>
          <span class="chat-row-preview">{{ formatCount(totalMessages) }}</span>
        </span>
      </router-link>

      <div v-if="initialLoading && !rows.length" class="space-y-1 px-2 py-1" :aria-label="t('common.loading')">
        <div
          v-for="index in 5"
          :key="index"
          class="flex items-center gap-3 rounded-xl px-1 py-2"
        >
          <span class="h-10 w-10 animate-pulse rounded-full bg-panel2 motion-reduce:animate-none"></span>
          <span class="min-w-0 flex-1 space-y-1.5">
            <span class="block h-3 w-2/3 animate-pulse rounded bg-panel2 motion-reduce:animate-none"></span>
            <span class="block h-2.5 w-1/2 animate-pulse rounded bg-panel2/70 motion-reduce:animate-none"></span>
          </span>
        </div>
      </div>

      <div v-else-if="failed && !rows.length" class="px-3 py-6 text-center text-meta">
        <p class="text-danger">{{ t("common.failed") }}</p>
        <button type="button" class="mt-2 text-accent hover:underline" @click="loadChats">
          {{ t("common.retry") }}
        </button>
      </div>

      <p v-else-if="!rows.length" class="px-4 py-8 text-center text-meta leading-5 text-muted">
        {{ query.trim() ? t("search.empty") : t("shell.noChatsHint") }}
      </p>

      <router-link
        v-for="(chat, index) in rows"
        v-else
        :key="chat.tg_chat_id"
        :to="`/chat/${chat.tg_chat_id}`"
        class="chat-row group"
        :class="rowClass(chat, index)"
        :aria-current="chatActive(chat) ? 'page' : undefined"
        :title="chat.title"
        draggable="false"
        active-class=""
        exact-active-class=""
        @contextmenu="openContextMenu($event, chat)"
        @keydown="onRowKeydown($event, chat)"
        @dragover="onDragOver($event, chat)"
        @drop="onDrop($event, chat)"
        @pointerdown="onRowPointerDown($event, chat)"
        @pointermove="longPress.onPointerMove"
        @pointerup="longPress.onPointerUp"
        @pointercancel="longPress.onPointerCancel"
        @click.capture="longPress.onClickCapture"
      >
        <span class="chat-row-indicator" aria-hidden="true" />
        <span
          v-if="!query.trim()"
          class="chat-drag-handle"
          draggable="true"
          aria-hidden="true"
          :title="t('conversation.dragHandle')"
          @click.prevent.stop
          @dragstart.stop="onDragStart($event, chat)"
          @dragend="onDragEnd"
        >
          <AppIcon name="grip" :size="14" />
        </span>
        <Avatar kind="chat" :id="chat.tg_chat_id" :name="chat.title" :size="40" />
        <span class="chat-row-main">
          <span class="chat-row-top">
            <span class="chat-row-title">{{ chat.title }}</span>
            <AppIcon
              v-if="chat.pinned"
              name="pin"
              :size="13"
              class="chat-row-pin shrink-0 text-accent"
            />
            <span v-if="chat.timeLabel" class="chat-row-time">{{ chat.timeLabel }}</span>
          </span>
          <span class="chat-row-bottom">
            <span class="chat-row-preview">{{ chat.preview || "—" }}</span>
            <span class="chat-row-count">{{ chat.countLabel }}</span>
          </span>
        </span>
      </router-link>
    </div>

    <div class="sr-only" aria-live="polite" aria-atomic="true">{{ announcement }}</div>

    <MessageContextMenu
      :open="menuOpen"
      :x="menuX"
      :y="menuY"
      :label="t('conversation.actions')"
      :items="menuItems"
      @select="onMenuSelect"
      @close="closeMenu"
    />
  </div>
</template>

<style scoped>
.chat-row {
  position: relative;
  display: flex;
  width: 100%;
  align-items: center;
  gap: 0.75rem;
  border-radius: 0.875rem;
  padding: 0.5rem 0.625rem;
  text-align: left;
  color: rgb(var(--color-fg2));
  transition:
    background-color 150ms ease,
    color 150ms ease;
}
.chat-row + .chat-row {
  margin-top: 0.125rem;
}
.chat-row:hover {
  background-color: rgb(var(--color-panel2) / 0.65);
  color: rgb(var(--color-fg));
}
.chat-row-active {
  background-color: rgb(var(--color-panel2) / 0.9);
  color: rgb(var(--color-fg));
  box-shadow: inset 0 0 0 1px rgb(var(--color-line) / 0.6);
}
.chat-row-indicator {
  position: absolute;
  left: 0;
  top: 50%;
  height: 1.5rem;
  width: 3px;
  transform: translateY(-50%) scaleY(0.4);
  border-radius: 0 9999px 9999px 0;
  background-color: rgb(var(--color-accent));
  opacity: 0;
  transition:
    opacity 150ms ease,
    transform 150ms ease;
}
.chat-row-active .chat-row-indicator {
  opacity: 1;
  transform: translateY(-50%) scaleY(1);
}
.chat-row-main {
  display: flex;
  min-width: 0;
  flex: 1 1 0%;
  flex-direction: column;
  gap: 0.125rem;
}
.chat-row-top,
.chat-row-bottom {
  display: flex;
  min-width: 0;
  align-items: baseline;
  gap: 0.5rem;
}
.chat-row-title {
  min-width: 0;
  flex: 1 1 0%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 0.8125rem;
  font-weight: 600;
  line-height: 1.2rem;
  color: rgb(var(--color-fg));
}
.chat-row-time {
  flex-shrink: 0;
  font-size: 10px;
  font-variant-numeric: tabular-nums;
  color: rgb(var(--color-muted) / 0.8);
}
.chat-row-preview {
  min-width: 0;
  flex: 1 1 0%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 0.75rem;
  line-height: 1.05rem;
  color: rgb(var(--color-muted));
}
.chat-row-count {
  flex-shrink: 0;
  min-width: 1.25rem;
  border-radius: 9999px;
  background-color: rgb(var(--color-panel2) / 0.85);
  padding: 0 0.35rem;
  text-align: center;
  font-size: 10px;
  font-variant-numeric: tabular-nums;
  line-height: 1.15rem;
  color: rgb(var(--color-muted));
}
.chat-row-active .chat-row-count {
  background-color: rgb(var(--color-accent) / 0.14);
  color: rgb(var(--color-accent));
}

.chat-drag-handle {
  position: absolute;
  left: 0.25rem;
  top: 50%;
  z-index: 3;
  display: grid;
  width: 1.25rem;
  height: 2rem;
  place-items: center;
  transform: translateY(-50%);
  border-radius: 9999px;
  background-color: rgb(var(--color-panel2) / 0.94);
  color: rgb(var(--color-muted) / 0.8);
  cursor: grab;
  opacity: 0;
  transition: opacity 120ms ease;
}
.chat-row:hover .chat-drag-handle,
.chat-row:focus-within .chat-drag-handle,
.chat-row-dragging .chat-drag-handle {
  opacity: 1;
}
.chat-drag-handle:active {
  cursor: grabbing;
}
.chat-row-dragging {
  opacity: 0.45;
}
.chat-row-drag-over {
  box-shadow: inset 0 2px 0 0 rgb(var(--color-accent));
}
.chat-row-drag-after {
  box-shadow: inset 0 -2px 0 0 rgb(var(--color-accent));
}
.chat-row-section-start {
  margin-top: 0.4rem;
  border-top: 1px solid rgb(var(--color-line) / 0.55);
  border-top-left-radius: 0;
  border-top-right-radius: 0;
  padding-top: 0.65rem;
}
.chat-row-pin {
  color: rgb(var(--color-accent));
}
@media (hover: none), (max-width: 767.98px) {
  .chat-drag-handle {
    display: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  .chat-row,
  .chat-row-indicator,
  .chat-drag-handle {
    transition: none;
  }
}
</style>
