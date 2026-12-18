<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";

interface MessageMenuAction {
  id: string;
  label: string;
  destructive?: boolean;
  disabled?: boolean;
  dividerBefore?: boolean;
}

type CloseReason = "escape" | "outside" | "select" | "viewport";

const props = defineProps<{
  open: boolean;
  x: number;
  y: number;
  label: string;
  items: MessageMenuAction[];
}>();

const emit = defineEmits<{
  (e: "select", id: string): void;
  (e: "close", reason: CloseReason): void;
}>();

const menuEl = ref<HTMLElement | null>(null);
const position = ref({ left: 0, top: 0 });
const margin = 8;

function menuButtons(): HTMLElement[] {
  if (!menuEl.value) return [];
  return Array.from(
    menuEl.value.querySelectorAll<HTMLElement>("button:not([disabled])"),
  );
}

function focusFirst() {
  menuButtons()[0]?.focus();
}

function placeMenu() {
  if (!menuEl.value) return;
  const rect = menuEl.value.getBoundingClientRect();
  let left = props.x;
  let top = props.y;

  if (left + rect.width + margin > window.innerWidth) {
    left = window.innerWidth - rect.width - margin;
  }
  if (top + rect.height + margin > window.innerHeight) {
    top = window.innerHeight - rect.height - margin;
  }

  position.value = {
    left: Math.max(margin, left),
    top: Math.max(margin, top),
  };
}

function close(reason: CloseReason) {
  emit("close", reason);
}

function onDocumentPointerDown(event: PointerEvent) {
  if (!props.open) return;
  const target = event.target as Node | null;
  if (target && menuEl.value?.contains(target)) return;
  close("outside");
}

function onDocumentKeydown(event: KeyboardEvent) {
  if (!props.open) return;

  if (event.key === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    close("escape");
    return;
  }

  const buttons = menuButtons();
  if (event.key === "Tab") {
    if (buttons.length === 0) {
      event.preventDefault();
      menuEl.value?.focus();
      return;
    }
    const first = buttons[0];
    const last = buttons[buttons.length - 1];
    const active = document.activeElement as HTMLElement | null;
    if (!menuEl.value?.contains(active)) {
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
    return;
  }

  if (
    event.key === "ArrowDown" ||
    event.key === "ArrowUp" ||
    event.key === "Home" ||
    event.key === "End"
  ) {
    if (buttons.length === 0) return;
    event.preventDefault();
    const active = document.activeElement as HTMLElement | null;
    const current = buttons.indexOf(active ?? buttons[0]);
    let next = current;
    if (event.key === "ArrowDown") next = (current + 1) % buttons.length;
    else if (event.key === "ArrowUp")
      next = (current - 1 + buttons.length) % buttons.length;
    else if (event.key === "Home") next = 0;
    else next = buttons.length - 1;
    buttons[next]?.focus();
  }
}

function onViewportChange() {
  if (!props.open) return;
  close("viewport");
}

function onDocumentScroll(event: Event) {
  if (!props.open) return;
  const target = event.target as Node | null;
  if (target && menuEl.value?.contains(target)) return;
  close("viewport");
}

function bindListeners() {
  document.addEventListener("pointerdown", onDocumentPointerDown, true);
  document.addEventListener("keydown", onDocumentKeydown, true);
  window.addEventListener("resize", onViewportChange);
  window.addEventListener("scroll", onDocumentScroll, true);
}

function unbindListeners() {
  document.removeEventListener("pointerdown", onDocumentPointerDown, true);
  document.removeEventListener("keydown", onDocumentKeydown, true);
  window.removeEventListener("resize", onViewportChange);
  window.removeEventListener("scroll", onDocumentScroll, true);
}

watch(
  () => props.open,
  async (open) => {
    if (!open) return;
    position.value = { left: props.x, top: props.y };
    await nextTick();
    placeMenu();
    focusFirst();
  },
);

watch(
  () => [props.x, props.y],
  async () => {
    if (!props.open) return;
    position.value = { left: props.x, top: props.y };
    await nextTick();
    placeMenu();
  },
);

watch(
  () => props.open,
  (open, previous) => {
    if (open && !previous) bindListeners();
    else if (!open && previous) unbindListeners();
  },
  { immediate: true },
);

onMounted(() => {
  if (props.open) bindListeners();
});

onBeforeUnmount(() => {
  unbindListeners();
});
</script>

<template>
  <Teleport to="body">
    <div class="contents">
      <div
        v-if="open"
        class="fixed inset-0 z-[59] bg-black/40 sm:hidden"
        aria-hidden="true"
        @click="close('outside')"
      ></div>
      <Transition name="context-menu">
        <div
          v-if="open"
          ref="menuEl"
          role="menu"
          aria-orientation="vertical"
          :aria-label="label"
          tabindex="-1"
          class="context-menu-panel fixed z-toast min-w-[13rem] max-w-[calc(100vw-1rem)] overflow-hidden rounded-xl border border-line bg-panel py-1 text-body text-fg shadow-depth-overlay outline-none"
          :style="{ left: `${position.left}px`, top: `${position.top}px` }"
        >
          <div
            class="mx-auto mb-1 mt-0.5 h-1 w-10 rounded-full bg-line/80 sm:hidden"
            aria-hidden="true"
          ></div>
        <template v-for="item in items" :key="item.id">
          <div
            v-if="item.dividerBefore"
            class="my-1 border-t border-line/70"
            role="separator"
          ></div>
          <button
            type="button"
            role="menuitem"
            :disabled="item.disabled"
            class="flex min-h-[44px] w-full items-center px-3.5 py-2.5 text-left transition-colors duration-fast hover:bg-panel2 focus-visible:bg-panel2 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50"
            :class="item.destructive ? 'text-danger hover:bg-danger/10' : 'text-fg'"
            @click="emit('select', item.id)"
          >
            <span class="min-w-0 flex-1 truncate">{{ item.label }}</span>
          </button>
          </template>
        </div>
      </Transition>
    </div>
  </Teleport>
</template>

<style scoped>
.context-menu-enter-active,
.context-menu-leave-active {
  transition:
    opacity 120ms ease-out,
    transform 120ms ease-out;
}

.context-menu-enter-from,
.context-menu-leave-to {
  opacity: 0;
  transform: scale(0.97);
}

@media (max-width: 639px) {
  .context-menu-panel {
    left: 0 !important;
    right: 0;
    top: auto !important;
    bottom: 0;
    width: 100%;
    min-width: 0;
    max-width: none;
    max-height: min(72vh, 34rem);
    max-height: min(72dvh, 34rem);
    overflow-y: auto;
    border-radius: 1rem 1rem 0 0;
    padding-bottom: calc(0.25rem + var(--safe-bottom));
  }
}

@media (prefers-reduced-motion: reduce) {
  .context-menu-enter-active,
  .context-menu-leave-active {
    transition: none;
  }

  .context-menu-enter-from,
  .context-menu-leave-to {
    transform: none;
  }
}
</style>
