<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { formatDateTime } from "../../lib/datetime";
import { useI18n } from "../../lib/i18n";
import { formatMessageTime, messageDayKey, messageDayLabel } from "../chat/chatGroups";
import MediaLightbox from "../MediaLightbox.vue";
import AppIcon from "../ui/AppIcon.vue";
import EmptyState from "../ui/EmptyState.vue";
import IconButton from "../ui/IconButton.vue";

type ShareGalleryCategory = "photo" | "video" | "file";
type ShareGalleryFilter = "all" | ShareGalleryCategory;
type ThumbState = "loading" | "loaded" | "failed";

interface ShareGalleryItem {
  key: string;
  mediaId: number;
  messageId: number;
  kind: string;
  category: ShareGalleryCategory;
  src: string;
  thumb: string | null;
  fileName: string | null;
  mime: string | null;
  sizeBytes: number | null;
  stickerFormat: string | null;
  date: string | null;
  status: string;
  hasSpoiler: boolean;
}

interface ShareGalleryGroup {
  key: string;
  label: string;
  items: ShareGalleryItem[];
}

const props = withDefaults(
  defineProps<{
    open: boolean;
    items?: ShareGalleryItem[];
  }>(),
  { items: () => [] },
);

const emit = defineEmits<{ (e: "close"): void }>();

const { t } = useI18n();
const panel = ref<HTMLElement | null>(null);
const closeButton = ref<{ focus: () => void } | null>(null);
const filter = ref<ShareGalleryFilter>("all");
const lightboxOpen = ref(false);
const lightboxIndex = ref(0);
const thumbState = ref<Record<string, ThumbState>>({});
let previousFocus: HTMLElement | null = null;
let previousOverflow = "";
let locked = false;

const counts = computed<Record<ShareGalleryFilter, number>>(() => {
  const result: Record<ShareGalleryFilter, number> = {
    all: props.items.length,
    photo: 0,
    video: 0,
    file: 0,
  };
  for (const item of props.items) result[item.category] += 1;
  return result;
});

const filterOptions = computed(() => [
  { key: "all" as const, label: t("share.galleryAll"), count: counts.value.all },
  { key: "photo" as const, label: t("share.galleryPhotos"), count: counts.value.photo },
  { key: "video" as const, label: t("share.galleryVideos"), count: counts.value.video },
  { key: "file" as const, label: t("share.galleryFiles"), count: counts.value.file },
]);

const filteredItems = computed(() =>
  filter.value === "all"
    ? props.items
    : props.items.filter((item) => item.category === filter.value),
);

const groups = computed<ShareGalleryGroup[]>(() => {
  const result = new Map<string, ShareGalleryGroup>();
  for (const item of filteredItems.value) {
    const key = messageDayKey(item.date) || "unknown";
    let group = result.get(key);
    if (!group) {
      group = { key, label: messageDayLabel(item.date), items: [] };
      result.set(key, group);
    }
    group.items.push(item);
  }
  return [...result.values()];
});

const lightboxItems = computed(() =>
  filteredItems.value.filter(isPlayable).map((item) => {
    const kind = lightboxKind(item);
    return {
      id: item.key,
      src: lightboxSrc(item),
      kind,
      poster: item.thumb,
      thumb: item.thumb || (kind === "image" ? lightboxSrc(item) : null),
      alt: item.fileName || categoryLabel(item.category),
      fileName: item.fileName,
      mime: item.mime,
    };
  }),
);

function categoryLabel(category: ShareGalleryCategory): string {
  if (category === "photo") return t("share.galleryPhotos");
  if (category === "video") return t("share.galleryVideos");
  return t("share.galleryFiles");
}

function statusLabel(item: ShareGalleryItem): string {
  if (item.status === "failed") return t("chat.mediaFailed");
  if (item.status === "downloading") return t("chat.mediaDownloading");
  return t("chat.mediaProcessing");
}

function isActionable(item: ShareGalleryItem): boolean {
  return item.status === "ready" && !!item.src;
}

function isPlayable(item: ShareGalleryItem): boolean {
  return item.category !== "file" && isActionable(item);
}

function lightboxKind(item: ShareGalleryItem): "image" | "video" {
  return item.category === "video" ? "video" : "image";
}

function lightboxSrc(item: ShareGalleryItem): string {
  if (item.kind === "sticker" && item.stickerFormat === "tgs") {
    return item.thumb || item.src;
  }
  return item.src;
}

function itemLabel(item: ShareGalleryItem): string {
  return item.fileName || categoryLabel(item.category);
}

function itemTitle(item: ShareGalleryItem): string {
  const parts = [formatDateTime(item.date), categoryLabel(item.category)];
  if (item.fileName) parts.push(item.fileName);
  else if (item.mime) parts.push(item.mime);
  if (!isActionable(item)) parts.push(statusLabel(item));
  return parts.filter(Boolean).join(" · ");
}

function itemAriaLabel(item: ShareGalleryItem): string {
  const parts = [itemLabel(item), categoryLabel(item.category)];
  if (!isActionable(item)) parts.push(statusLabel(item));
  return parts.join(" · ");
}

function thumbStatus(key: string): ThumbState {
  return thumbState.value[key] ?? "loading";
}

function markThumb(key: string, state: ThumbState) {
  thumbState.value = { ...thumbState.value, [key]: state };
}

function openItem(item: ShareGalleryItem) {
  if (!isActionable(item)) return;
  if (item.category === "file") {
    window.open(item.src, "_blank", "noopener,noreferrer");
    return;
  }
  const index = lightboxItems.value.findIndex((entry) => entry.id === item.key);
  if (index < 0) return;
  lightboxIndex.value = index;
  lightboxOpen.value = true;
}

async function onLightboxClose() {
  lightboxOpen.value = false;
  await nextTick();
  if (props.open) document.body.style.overflow = "hidden";
}

function close() {
  lightboxOpen.value = false;
  emit("close");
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
  if (!props.open || lightboxOpen.value) return;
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
  } else if (active === last || !panel.value.contains(active)) {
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
      lightboxOpen.value = false;
      thumbState.value = {};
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
        :aria-label="t('share.galleryTitle')"
        tabindex="-1"
        class="flex max-h-[92dvh] w-full max-w-3xl flex-col overflow-hidden rounded-t-2xl border border-line/60 bg-panel text-fg shadow-depth-overlay outline-none sm:max-h-[85dvh] sm:rounded-2xl"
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
              {{ t("share.galleryTitle") }}
            </h2>
            <p class="truncate text-meta text-muted">
              {{ t("share.galleryCount", { count: items.length }) }}
            </p>
          </div>
          <IconButton
            ref="closeButton"
            icon="close"
            :label="t('common.close')"
            :size="17"
            class="min-h-[44px] min-w-[44px]"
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
              items.length ? t('share.galleryFilterEmpty') : t('share.galleryEmpty')
            "
            :hint="t('share.galleryEmptyHint')"
          />

          <div v-else class="space-y-4">
            <section v-for="group in groups" :key="group.key" class="min-w-0">
              <h3
                class="sticky top-0 z-10 -mx-4 mb-2 bg-panel/95 px-4 py-1.5 text-meta font-semibold uppercase tracking-[0.08em] text-muted backdrop-blur-sm"
              >
                {{ group.label || t("common.unknown") }}
              </h3>
              <ul class="grid grid-cols-2 gap-2 sm:grid-cols-3 md:grid-cols-4">
                <li v-for="item in group.items" :key="item.key" class="min-w-0">
                  <button
                    type="button"
                    class="group flex min-h-[44px] w-full min-w-0 flex-col overflow-hidden rounded-xl border border-line/60 bg-panel2/40 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
                    :class="
                      isActionable(item)
                        ? 'hover:border-accent/50 hover:bg-panel2/70'
                        : 'opacity-70'
                    "
                    :title="itemTitle(item)"
                    :aria-label="itemAriaLabel(item)"
                    :aria-disabled="!isActionable(item)"
                    @click="openItem(item)"
                  >
                    <span
                      class="relative block aspect-square w-full overflow-hidden bg-panel2"
                    >
                      <img
                        v-if="item.thumb && thumbStatus(item.key) !== 'failed'"
                        :src="item.thumb"
                        alt=""
                        class="h-full w-full object-cover transition-opacity duration-200"
                        :class="
                          thumbStatus(item.key) === 'loaded'
                            ? 'opacity-100'
                            : 'opacity-0'
                        "
                        loading="lazy"
                        decoding="async"
                        @load="markThumb(item.key, 'loaded')"
                        @error="markThumb(item.key, 'failed')"
                      />
                      <span
                        v-if="!item.thumb || thumbStatus(item.key) === 'failed'"
                        class="absolute inset-0 grid place-items-center text-muted"
                      >
                        <svg
                          v-if="item.category === 'file'"
                          viewBox="0 0 24 24"
                          fill="none"
                          stroke="currentColor"
                          stroke-width="1.8"
                          stroke-linecap="round"
                          stroke-linejoin="round"
                          class="h-6 w-6"
                          aria-hidden="true"
                        >
                          <path d="M6 3h8l4 4v14H6z" />
                          <path d="M14 3v5h5M9 13h6M9 17h4" />
                        </svg>
                        <svg
                          v-else-if="item.category === 'video'"
                          viewBox="0 0 24 24"
                          fill="none"
                          stroke="currentColor"
                          stroke-width="1.8"
                          stroke-linecap="round"
                          stroke-linejoin="round"
                          class="h-6 w-6"
                          aria-hidden="true"
                        >
                          <rect x="3" y="5" width="13" height="14" rx="2" />
                          <path d="m16 10 5-3v10l-5-3" />
                        </svg>
                        <AppIcon v-else name="inbox" :size="20" />
                      </span>
                      <span
                        class="pointer-events-none absolute left-1.5 top-1.5 max-w-[calc(100%-0.75rem)] truncate rounded-full bg-black/55 px-2 py-0.5 text-micro font-medium text-white"
                      >
                        {{ categoryLabel(item.category) }}
                      </span>
                      <span
                        v-if="item.category === 'video'"
                        class="pointer-events-none absolute inset-0 grid place-items-center"
                        aria-hidden="true"
                      >
                        <span
                          class="grid h-9 w-9 place-items-center rounded-full bg-black/55 text-white"
                        >
                          <svg viewBox="0 0 24 24" fill="currentColor" class="h-4 w-4">
                            <path d="M8 5v14l11-7z" />
                          </svg>
                        </span>
                      </span>
                      <span
                        v-if="item.hasSpoiler"
                        class="pointer-events-none absolute inset-0 grid place-items-center bg-black/35 text-micro font-semibold text-white backdrop-blur-[2px]"
                        aria-hidden="true"
                      >
                        ◉
                      </span>
                      <span
                        v-if="!isActionable(item)"
                        class="pointer-events-none absolute right-1.5 top-1.5 rounded-full bg-black/60 px-2 py-0.5 text-micro text-white"
                      >
                        {{ statusLabel(item) }}
                      </span>
                    </span>
                    <span class="flex min-w-0 flex-col px-1.5 py-1">
                      <span class="truncate text-meta text-fg">{{ itemLabel(item) }}</span>
                      <span class="truncate text-micro text-muted">
                        {{ formatMessageTime(item.date) || t("common.unknown") }}
                      </span>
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

  <MediaLightbox
    :open="lightboxOpen"
    :items="lightboxItems"
    :start-index="lightboxIndex"
    @close="onLightboxClose"
  />
</template>
