<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref } from "vue";
import type { LocalThread } from "../../lib/api";
import { moveId } from "../../lib/conversation-order";
import { useI18n } from "../../lib/i18n";
import { formatMessageTime } from "../chat/chatGroups";
import { useLongPressMenu } from "../../lib/long-press-menu";
import AppIcon from "../ui/AppIcon.vue";
import EmptyState from "../ui/EmptyState.vue";
import MessageContextMenu from "../chat/MessageContextMenu.vue";

const props = withDefaults(
  defineProps<{
    threads: LocalThread[];
    activeId: number | null;
    loading?: boolean;
    allowDelete?: boolean;
  }>(),
  { loading: false, allowDelete: false },
);

const emit = defineEmits<{
  (e: "select", id: number): void;
  (e: "delete", thread: LocalThread): void;
  (e: "rename", thread: LocalThread): void;
  (e: "collect", thread: LocalThread): void;
  (e: "pin", id: number, pinned: boolean): void;
  (e: "reorder", ids: number[], pinned: boolean): void;
  (e: "reset-order"): void;
}>();

interface MenuAction {
  id: string;
  label: string;
  destructive?: boolean;
  disabled?: boolean;
  dividerBefore?: boolean;
}

const { t } = useI18n();
const menuOpen = ref(false);
const menuX = ref(0);
const menuY = ref(0);
const menuTarget = ref<LocalThread | null>(null);
const menuTrigger = ref<HTMLElement | null>(null);
const draggingId = ref<number | null>(null);
const dragOverId = ref<number | null>(null);
const dragOverAfter = ref(false);
const listEl = ref<HTMLElement | null>(null);
const announcement = ref("");
const longPressThread = ref<LocalThread | null>(null);
const longPress = useLongPressMenu((x, y, trigger) => {
  if (longPressThread.value) openMenu(longPressThread.value, x, y, trigger);
});

function onRowPointerDown(event: PointerEvent, thread: LocalThread) {
  longPressThread.value = thread;
  longPress.onPointerDown(event);
}

const menuItems = computed<MenuAction[]>(() => {
  const thread = menuTarget.value;
  if (!thread) return [];
  const pinned = Boolean(thread.pinned);
  const ids = props.threads
    .filter((item) => Boolean(item.pinned) === pinned)
    .map((item) => item.id);
  const index = ids.indexOf(thread.id);
  const items: MenuAction[] = [
    { id: "pin", label: pinned ? t("conversation.unpin") : t("conversation.pin") },
    { id: "up", label: t("conversation.moveUp"), disabled: index <= 0 },
    {
      id: "down",
      label: t("conversation.moveDown"),
      disabled: index < 0 || index >= ids.length - 1,
    },
    { id: "reset", label: t("conversation.resetOrder"), dividerBefore: true },
    { id: "rename", label: t("local.renameThread") },
    { id: "collect", label: t("collect.manage") },
  ];
  if (props.allowDelete) {
    items.push({
      id: "delete",
      label: t("local.deleteThread"),
      destructive: true,
      dividerBefore: true,
    });
  }
  return items;
});

function openMenu(thread: LocalThread, x: number, y: number, trigger: HTMLElement | null) {
  menuTarget.value = thread;
  menuTrigger.value = trigger;
  menuX.value = x;
  menuY.value = y;
  menuOpen.value = true;
}

function openContextMenu(event: MouseEvent, thread: LocalThread) {
  event.preventDefault();
  event.stopPropagation();
  const trigger = (event.currentTarget as HTMLElement | null)?.querySelector<HTMLElement>("button");
  openMenu(thread, event.clientX, event.clientY, trigger ?? null);
}

function onThreadKeydown(event: KeyboardEvent, thread: LocalThread) {
  if (event.key !== "ContextMenu" && !(event.shiftKey && event.key === "F10")) return;
  event.preventDefault();
  const trigger = event.currentTarget as HTMLElement | null;
  const rect = trigger?.getBoundingClientRect();
  openMenu(thread, rect ? rect.right - 8 : 12, rect ? rect.bottom : 12, trigger);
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

function onMenuSelect(id: string) {
  const thread = menuTarget.value;
  if (!thread) return;
  closeMenu("select");
  if (id === "pin") {
    emit("pin", thread.id, !thread.pinned);
  } else if (id === "reset") {
    emit("reset-order");
  } else if (id === "rename") {
    emit("rename", thread);
  } else if (id === "collect") {
    emit("collect", thread);
  } else if (id === "delete") {
    emit("delete", thread);
  } else if (id === "up" || id === "down") {
    const pinned = Boolean(thread.pinned);
    const ids = props.threads
      .filter((item) => Boolean(item.pinned) === pinned)
      .map((item) => item.id);
    const next = moveId(ids, thread.id, id === "up" ? -1 : 1);
    if (next) {
      announcement.value = t("conversation.orderSaved", { title: thread.title });
      emit("reorder", next, pinned);
    }
  }
}

function onDragKeydown(event: KeyboardEvent) {
  if (event.key !== "Escape") return;
  event.preventDefault();
  draggingId.value = null;
  dragOverId.value = null;
  dragOverAfter.value = false;
}

function onDragStart(event: DragEvent, thread: LocalThread) {
  draggingId.value = thread.id;
  dragOverId.value = null;
  dragOverAfter.value = false;
  window.addEventListener("keydown", onDragKeydown);
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", String(thread.id));
  }
}

function onDragOver(event: DragEvent, thread: LocalThread) {
  const sourceId = draggingId.value;
  if (sourceId == null) return;
  const source = props.threads.find((item) => item.id === sourceId);
  if (!source || Boolean(source.pinned) !== Boolean(thread.pinned)) return;
  event.preventDefault();
  if (event.dataTransfer) event.dataTransfer.dropEffect = "move";
  const rect = (event.currentTarget as HTMLElement).getBoundingClientRect();
  dragOverAfter.value = event.clientY > rect.top + rect.height / 2;
  if (dragOverId.value !== thread.id) dragOverId.value = thread.id;
  const scroller = listEl.value;
  if (scroller) {
    const box = scroller.getBoundingClientRect();
    if (event.clientY < box.top + 44) scroller.scrollTop -= 14;
    else if (event.clientY > box.bottom - 44) scroller.scrollTop += 14;
  }
}

function onDrop(event: DragEvent, thread: LocalThread) {
  event.preventDefault();
  const sourceId = draggingId.value;
  const after = dragOverAfter.value;
  draggingId.value = null;
  dragOverId.value = null;
  dragOverAfter.value = false;
  window.removeEventListener("keydown", onDragKeydown);
  if (sourceId == null || sourceId === thread.id) return;
  const pinned = Boolean(thread.pinned);
  const ids = props.threads
    .filter((item) => Boolean(item.pinned) === pinned)
    .map((item) => item.id);
  const from = ids.indexOf(sourceId);
  if (from < 0 || !ids.includes(thread.id)) return;
  const next = [...ids];
  next.splice(from, 1);
  const targetIndex = next.indexOf(thread.id);
  if (targetIndex < 0) return;
  next.splice(targetIndex + (after ? 1 : 0), 0, sourceId);
  announcement.value = t("conversation.orderSaved", { title: thread.title });
  emit("reorder", next, pinned);
}

function onDragEnd() {
  draggingId.value = null;
  dragOverId.value = null;
  dragOverAfter.value = false;
  window.removeEventListener("keydown", onDragKeydown);
}

function rowClass(thread: LocalThread, index: number) {
  return {
    "thread-row-active": thread.id === props.activeId,
    "thread-row-pinned": Boolean(thread.pinned),
    "thread-row-dragging": draggingId.value === thread.id,
    "thread-row-drag-over":
      dragOverId.value === thread.id &&
      draggingId.value !== thread.id &&
      !dragOverAfter.value,
    "thread-row-drag-after":
      dragOverId.value === thread.id &&
      draggingId.value !== thread.id &&
      dragOverAfter.value,
    "thread-row-section-start":
      index > 0 && Boolean(props.threads[index - 1]?.pinned) && !thread.pinned,
  };
}

onBeforeUnmount(() => {
  draggingId.value = null;
  dragOverId.value = null;
  window.removeEventListener("keydown", onDragKeydown);
});
</script>

<template>
  <div ref="listEl" class="min-h-0 flex-1 overflow-y-auto p-2">
    <p v-if="loading && !threads.length" class="px-2 py-3 text-meta text-muted">{{ t("common.loading") }}</p>
    <EmptyState
      v-else-if="!threads.length"
      :title="t('local.emptyThreads')"
      :hint="t('local.emptyThreadsHint')"
      class="m-2"
    >
      <slot name="empty-action" />
    </EmptyState>
    <div
      v-for="(thread, index) in threads"
      :key="thread.id"
      class="group relative mb-1 flex w-full items-start gap-2 rounded-xl px-2.5 py-2 transition-colors"
      :class="[
        thread.id === activeId
          ? 'thread-row-active bg-panel2/90 text-fg shadow-[inset_0_0_0_1px_rgb(var(--color-line)/0.6)]'
          : 'text-fg2 hover:bg-panel2/60',
        rowClass(thread, index),
      ]"
      @contextmenu="openContextMenu($event, thread)"
      @dragover="onDragOver($event, thread)"
      @drop="onDrop($event, thread)"
      @pointerdown="onRowPointerDown($event, thread)"
      @pointermove="longPress.onPointerMove"
      @pointerup="longPress.onPointerUp"
      @pointercancel="longPress.onPointerCancel"
      @click.capture="longPress.onClickCapture"
    >
      <span
        v-if="thread.id === activeId"
        class="absolute left-0 top-1/2 h-6 w-[3px] -translate-y-1/2 rounded-r-full bg-accent"
        aria-hidden="true"
      ></span>
      <span
        class="thread-drag-handle"
        draggable="true"
        aria-hidden="true"
        :title="t('conversation.dragHandle')"
        @dragstart.stop="onDragStart($event, thread)"
        @dragend="onDragEnd"
      >
        <AppIcon name="grip" :size="14" />
      </span>
      <button
        type="button"
        class="flex min-h-[44px] min-w-0 flex-1 items-start gap-2.5 text-left"
        :aria-current="thread.id === activeId ? 'true' : undefined"
        @click="emit('select', thread.id)"
        @keydown="onThreadKeydown($event, thread)"
      >
        <span class="mt-0.5 grid h-10 w-10 shrink-0 place-items-center rounded-full border border-line/50 bg-accent/10 text-meta font-semibold text-accent">
          {{ (thread.title || "?").slice(0, 1).toUpperCase() }}
        </span>
        <span class="min-w-0 flex-1">
          <span class="flex items-center justify-between gap-2">
            <span class="flex min-w-0 items-center gap-1">
              <span class="truncate text-compact font-semibold leading-5">{{ thread.title }}</span>
              <AppIcon
                v-if="thread.pinned"
                name="pin"
                :size="12"
                class="thread-pin shrink-0 text-accent"
              />
            </span>
            <span class="shrink-0 text-micro tabular-nums text-muted/80">{{ thread.last_message_at ? formatMessageTime(thread.last_message_at) : "" }}</span>
          </span>
          <span class="mt-0.5 block truncate text-meta text-muted">
            {{ t("local.messageCount", { count: thread.message_count }) }}
          </span>
        </span>
      </button>
      <button
        v-if="allowDelete"
        type="button"
        class="shrink-0 rounded-full p-1 text-muted opacity-0 transition-opacity hover:bg-danger/10 hover:text-danger focus-visible:opacity-100 group-hover:opacity-100 group-focus-within:opacity-100"
        :aria-label="t('local.deleteThread')"
        @click.stop="emit('delete', thread)"
      >×</button>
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
.thread-drag-handle {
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
.group:hover .thread-drag-handle,
.group:focus-within .thread-drag-handle,
.thread-row-dragging .thread-drag-handle {
  opacity: 1;
}
.thread-drag-handle:active {
  cursor: grabbing;
}
.thread-row-dragging {
  opacity: 0.45;
}
.thread-row-drag-over {
  box-shadow: inset 0 2px 0 0 rgb(var(--color-accent));
}
.thread-row-drag-after {
  box-shadow: inset 0 -2px 0 0 rgb(var(--color-accent));
}
.thread-row-section-start {
  margin-top: 0.4rem;
  border-top: 1px solid rgb(var(--color-line) / 0.55);
  border-top-left-radius: 0;
  border-top-right-radius: 0;
  padding-top: 0.65rem;
}
.thread-pin {
  color: rgb(var(--color-accent));
}
@media (hover: none), (max-width: 767.98px) {
  .thread-drag-handle {
    display: none;
  }
}
@media (prefers-reduced-motion: reduce) {
  .thread-drag-handle {
    transition: none;
  }
}
</style>
