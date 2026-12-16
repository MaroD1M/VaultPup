<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import type { PublicMessage } from "../../lib/api";
import { formatDateTime } from "../../lib/datetime";
import { useI18n } from "../../lib/i18n";
import ChatMediaThumb from "./ChatMediaThumb.vue";
import EmptyState from "../ui/EmptyState.vue";
import IconButton from "../ui/IconButton.vue";
import { formatMessageTime } from "./chatGroups";
import {
  buildGalleryItems,
  countGalleryItems,
  filterGalleryItems,
  groupGalleryItemsByDay,
  type ChatGalleryItem,
  type GalleryCategory,
  type GalleryFilter,
} from "./chatGallery";

const props = defineProps<{
  open: boolean;
  messages: PublicMessage[];
}>();

const emit = defineEmits<{
  (e: "close"): void;
  (e: "open", messageId: number): void;
}>();

const { t } = useI18n();
const panel = ref<HTMLElement | null>(null);
const closeButton = ref<{ focus: () => void } | null>(null);
const filter = ref<GalleryFilter>("all");
let previousFocus: HTMLElement | null = null;
let previousOverflow = "";
let locked = false;

const allItems = computed(() => buildGalleryItems(props.messages));
const counts = computed(() => countGalleryItems(allItems.value));
const filterOptions = computed(() => [
  { key: "all" as const, label: t("chat.galleryAll"), count: counts.value.all },
  {
    key: "photo" as const,
    label: t("chat.galleryPhotos"),
    count: counts.value.photo,
  },
  {
    key: "video" as const,
    label: t("chat.galleryVideos"),
    count: counts.value.video,
  },
  {
    key: "file" as const,
    label: t("chat.galleryFiles"),
    count: counts.value.file,
  },
]);
const filteredItems = computed(() =>
  filterGalleryItems(allItems.value, filter.value),
);
const groups = computed(() => groupGalleryItemsByDay(filteredItems.value));

function categoryLabel(category: GalleryCategory): string {
  if (category === "photo") return t("chat.galleryPhotos");
  if (category === "video") return t("chat.galleryVideos");
  return t("chat.galleryFiles");
}

function itemLabel(item: ChatGalleryItem): string {
  return item.fileName || categoryLabel(item.category);
}

function itemTitle(item: ChatGalleryItem): string {
  const parts = [formatDateTime(item.date), categoryLabel(item.category)];
  if (item.fileName) parts.push(item.fileName);
  else if (item.mime) parts.push(item.mime);
  return parts.filter(Boolean).join(" · ");
}

function close() {
  emit("close");
}

function openMessage(messageId: number) {
  emit("open", messageId);
}

function focusableElements(): HTMLElement[] {
  if (!panel.value) return [];
  return Array.from(
    panel.value.querySelectorAll<HTMLElement>(
      'button:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
    ),
  ).filter((element) => element.offsetParent !== null);
}

function onKeydown(event: KeyboardEvent) {
  if (!props.open) return;
  if (event.key === "Escape") {
    event.preventDefault();
    event.stopImmediatePropagation();
    close();
    return;
  }
  if (event.key !== "Tab" || !panel.value) return;
  const focusables = focusableElements();
  if (!focusables.length) {
    event.preventDefault();
    panel.value.focus();
    return;
  }
  const first = focusables[0];
  const last = focusables[focusables.length - 1];
  const active = document.activeElement as HTMLElement | null;
  if (event.shiftKey) {
    if (active === first || !panel.value.contains(active)) {
      event.preventDefault();
      last.focus();
    }
  } else if (active === last) {
    event.preventDefault();
    first.focus();
  }
}

function release() {
  document.removeEventListener("keydown", onKeydown);
  if (locked) {
    document.body.style.overflow = previousOverflow;
    locked = false;
  }
  previousFocus?.focus?.();
  previousFocus = null;
}

watch(
  () => props.open,
  async (open) => {
    if (open) {
      previousFocus = document.activeElement as HTMLElement | null;
      previousOverflow = document.body.style.overflow;
      locked = true;
      filter.value = "all";
      document.addEventListener("keydown", onKeydown);
      document.body.style.overflow = "hidden";
      await nextTick();
      closeButton.value?.focus();
    } else {
      release();
    }
  },
  { immediate: true },
);

onBeforeUnmount(release);
</script>

<template>
  <Teleport to="body">
    <div
      v-if="open"
      class="fixed inset-0 z-modal flex items-end justify-center bg-black/55 backdrop-blur-[2px] sm:items-center sm:p-6"
      @click.self="close"
    >
      <section
        ref="panel"
        role="dialog"
        aria-modal="true"
        :aria-label="t('chat.galleryTitle')"
        tabindex="-1"
        class="flex max-h-[92dvh] w-full max-w-3xl flex-col overflow-hidden rounded-t-2xl border border-line/60 bg-panel text-fg shadow-depth-overlay outline-none sm:max-h-[85dvh] sm:rounded-2xl"
        @keydown="onKeydown"
      >
        <div
          class="mx-auto mt-1.5 h-1 w-10 shrink-0 rounded-full bg-line/80 sm:hidden"
          aria-hidden="true"
        ></div>

        <header
          class="flex min-h-toolbar shrink-0 items-center justify-between gap-2 border-b border-line px-4 py-2.5"
        >
          <div class="min-w-0">
            <h2 class="truncate text-title font-semibold">
              {{ t("chat.galleryTitle") }}
            </h2>
            <p class="truncate text-meta text-muted">
              {{ t("chat.galleryLoadedHint", { count: messages.length }) }}
            </p>
          </div>
          <IconButton
            ref="closeButton"
            icon="close"
            :label="t('common.close')"
            :size="17"
            @click="close"
          />
        </header>

        <div
          class="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-line/70 px-4 py-2.5"
        >
          <button
            v-for="option in filterOptions"
            :key="option.key"
            type="button"
            class="inline-flex min-h-[44px] items-center gap-1.5 rounded-full border px-3 text-meta transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
            :class="
              filter === option.key
                ? 'border-accent/40 bg-accent/15 text-accent'
                : 'border-line/70 bg-panel2/60 text-fg2 hover:bg-panel2'
            "
            :aria-pressed="filter === option.key"
            @click="filter = option.key"
          >
            {{ option.label }}
            <span class="tabular-nums text-micro opacity-70">{{ option.count }}</span>
          </button>
        </div>

        <div
          class="min-h-0 flex-1 overflow-y-auto overflow-x-hidden overscroll-contain px-4 py-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))]"
        >
          <EmptyState
            v-if="!filteredItems.length"
            icon="inbox"
            :title="
              allItems.length ? t('chat.galleryFilterEmpty') : t('chat.galleryEmpty')
            "
            :hint="t('chat.galleryEmptyHint')"
          />

          <div v-else class="space-y-4">
            <section v-for="group in groups" :key="group.key">
              <h3
                class="sticky top-0 z-10 -mx-4 mb-2 bg-panel/95 px-4 py-1.5 text-meta font-semibold uppercase tracking-[0.08em] text-muted backdrop-blur-sm"
              >
                {{ group.label || t("common.unknown") }}
              </h3>
              <ul class="grid grid-cols-2 gap-2 sm:grid-cols-3 md:grid-cols-4">
                <li
                  v-for="item in group.items"
                  :key="item.key"
                  class="min-w-0"
                >
                  <div class="relative">
                    <ChatMediaThumb
                      :src="item.src"
                      :kind="item.kind"
                      :has-spoiler="item.hasSpoiler"
                      :label="itemLabel(item)"
                      @click="openMessage(item.messageId)"
                    />
                    <span
                      class="pointer-events-none absolute left-1.5 top-1.5 max-w-[calc(100%-0.75rem)] truncate rounded-full bg-black/55 px-2 py-0.5 text-micro font-medium text-[#ffffff]"
                    >
                      {{ categoryLabel(item.category) }}
                    </span>
                  </div>
                  <button
                    type="button"
                    class="mt-1 flex min-h-[44px] w-full min-w-0 flex-col justify-center rounded-lg px-1 py-0.5 text-left transition-colors hover:bg-panel2/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
                    :title="itemTitle(item)"
                    @click="openMessage(item.messageId)"
                  >
                    <span class="truncate text-meta text-fg">{{ itemLabel(item) }}</span>
                    <span class="truncate text-micro text-muted">
                      {{ formatMessageTime(item.date) || t("common.unknown") }}
                    </span>
                  </button>
                </li>
              </ul>
            </section>
          </div>
        </div>
      </section>
    </div>
  </Teleport>
</template>
