<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { lockBodyScroll } from "../lib/scroll-lock";
import { useI18n } from "../lib/i18n";
import { mediaDownloadName } from "../lib/download-name";

type LightboxKind = "image" | "video";

interface LightboxItem {
  id: number | string;
  src: string;
  kind: LightboxKind;
  poster?: string | null;
  thumb?: string | null;
  alt?: string;
  fileName?: string | null;
  mime?: string | null;
}

const props = defineProps<{
  open: boolean;
  src?: string;
  alt?: string;
  kind?: LightboxKind;
  poster?: string | null;
  mime?: string | null;
  items?: LightboxItem[];
  startIndex?: number;
}>();

const emit = defineEmits<{ (e: "close"): void }>();

const { t } = useI18n();
const panel = ref<HTMLElement | null>(null);
const closeButton = ref<HTMLButtonElement | null>(null);
const currentIndex = ref(0);
const zoom = ref(1);
let previousFocus: HTMLElement | null = null;
let releaseScrollLock: (() => void) | null = null;

const gallery = computed<LightboxItem[]>(() => {
  if (props.items && props.items.length > 0) return props.items;
  if (!props.src) return [];
  return [
    {
      id: "single",
      src: props.src,
      kind: props.kind ?? "image",
      poster: props.poster ?? null,
      thumb: props.poster ?? (props.kind === "video" ? null : props.src),
      alt: props.alt,
      mime: props.mime ?? null,
    },
  ];
});
const current = computed<LightboxItem | null>(
  () => gallery.value[currentIndex.value] ?? gallery.value[0] ?? null,
);
const hasMultiple = computed(() => gallery.value.length > 1);
const isImage = computed(() => current.value?.kind === "image");
const canZoomOut = computed(() => zoom.value > 1);
const canZoomIn = computed(() => zoom.value < 4);

watch(
  () => props.open,
  async (open) => {
    if (open) {
      previousFocus = document.activeElement as HTMLElement | null;
      document.addEventListener("keydown", onKeydown);
      if (!releaseScrollLock) releaseScrollLock = lockBodyScroll();
      currentIndex.value = clampIndex(props.startIndex ?? 0);
      zoom.value = 1;
      await nextTick();
      closeButton.value?.focus();
    } else {
      document.removeEventListener("keydown", onKeydown);
      releaseScrollLock?.();
      releaseScrollLock = null;
      previousFocus?.focus?.();
      previousFocus = null;
    }
  },
  { immediate: true },
);

watch(
  () => props.startIndex,
  (value) => {
    if (!props.open) return;
    currentIndex.value = clampIndex(value ?? 0);
  },
);

watch(
  () => gallery.value.length,
  (length) => {
    if (length === 0) {
      currentIndex.value = 0;
      return;
    }
    if (currentIndex.value > length - 1) currentIndex.value = length - 1;
  },
);

watch(currentIndex, () => {
  zoom.value = 1;
});

onBeforeUnmount(() => {
  document.removeEventListener("keydown", onKeydown);
  releaseScrollLock?.();
  releaseScrollLock = null;
});

function clampIndex(value: number): number {
  if (gallery.value.length === 0) return 0;
  return Math.min(Math.max(value, 0), gallery.value.length - 1);
}

function close() {
  emit("close");
}

function goTo(index: number) {
  currentIndex.value = clampIndex(index);
}

function step(delta: number) {
  if (!hasMultiple.value) return;
  const length = gallery.value.length;
  currentIndex.value = (currentIndex.value + delta + length) % length;
}

function zoomBy(delta: number) {
  if (!isImage.value) return;
  zoom.value = Math.min(4, Math.max(1, Math.round((zoom.value + delta) * 100) / 100));
}

function downloadCurrent() {
  const item = current.value;
  if (!item?.src) return;
  const link = document.createElement("a");
  link.href = item.src;
  link.download = mediaDownloadName(item);
  document.body.appendChild(link);
  link.click();
  link.remove();
}

function onKeydown(event: KeyboardEvent) {
  if (!props.open) return;
  if (event.key === "Escape") {
    event.preventDefault();
    event.stopImmediatePropagation();
    close();
    return;
  }
  const target = event.target instanceof HTMLElement ? event.target : null;
  if (
    (event.key === "ArrowLeft" || event.key === "ArrowRight") &&
    target?.closest("video, audio, input, textarea, select")
  ) {
    return;
  }
  if (event.key === "ArrowLeft") {
    event.preventDefault();
    step(-1);
    return;
  }
  if (event.key === "ArrowRight") {
    event.preventDefault();
    step(1);
    return;
  }
  if (event.key !== "Tab" || !panel.value) return;
  const focusable = panel.value.querySelectorAll<HTMLElement>(
    'button:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
  );
  if (focusable.length === 0) {
    event.preventDefault();
    panel.value.focus();
    return;
  }
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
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
</script>

<template>
  <Teleport to="body">
    <div
      v-if="open"
      data-media-lightbox
      class="safe-overlay fixed inset-0 z-[60] flex items-center justify-center overflow-hidden bg-black/85 backdrop-blur-sm"
      @click.self="close"
    >
      <div
        ref="panel"
        role="dialog"
        aria-modal="true"
        :aria-label="t('media.preview')"
        tabindex="-1"
        class="relative flex max-h-full max-w-full flex-col items-center justify-center outline-none"
      >
        <div class="relative flex min-h-0 items-center justify-center">
          <video
            v-if="current && current.kind === 'video'"
            :key="current.id"
            :src="current.src"
            :poster="current.poster || undefined"
            class="lightbox-media max-h-[74vh] max-w-[92vw] rounded-2xl object-contain shadow-depth-overlay"
            autoplay
            loop
            controls
            playsinline
          />
          <img
            v-else-if="current"
            :key="current.id"
            :src="current.src"
            :alt="current.alt || t('media.preview')"
            :style="{ transform: `scale(${zoom})` }"
            class="lightbox-media lightbox-image max-h-[74vh] max-w-[92vw] rounded-2xl object-contain shadow-depth-overlay"
          />
          <button
            v-if="hasMultiple"
            type="button"
            class="lightbox-nav left-0"
            :aria-label="t('media.previous')"
            @click="step(-1)"
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
              <path d="m15 18-6-6 6-6" />
            </svg>
          </button>
          <button
            v-if="hasMultiple"
            type="button"
            class="lightbox-nav right-0"
            :aria-label="t('media.next')"
            @click="step(1)"
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
              <path d="m9 18 6-6-6-6" />
            </svg>
          </button>
        </div>

        <div class="lightbox-toolbar">
          <template v-if="isImage">
            <button
              type="button"
              class="lightbox-tool"
              :disabled="!canZoomOut"
              :aria-label="t('media.zoomOut')"
              :title="t('media.zoomOut')"
              @click="zoomBy(-0.25)"
            >
              <span aria-hidden="true">−</span>
            </button>
            <span class="lightbox-zoom tabular-nums">{{ Math.round(zoom * 100) }}%</span>
            <button
              type="button"
              class="lightbox-tool"
              :disabled="!canZoomIn"
              :aria-label="t('media.zoomIn')"
              :title="t('media.zoomIn')"
              @click="zoomBy(0.25)"
            >
              <span aria-hidden="true">+</span>
            </button>
          </template>
          <button
            type="button"
            class="lightbox-tool"
            :aria-label="t('media.download')"
            :title="t('media.download')"
            @click="downloadCurrent"
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M12 3v12m0 0 4-4m-4 4-4-4M4 19h16" />
            </svg>
          </button>
        </div>

        <div v-if="hasMultiple" class="lightbox-thumbs">
          <button
            v-for="(item, index) in gallery"
            :key="item.id"
            type="button"
            class="lightbox-thumb"
            :class="{ 'is-active': index === currentIndex }"
            :aria-label="item.alt || t('media.open')"
            :aria-current="index === currentIndex ? 'true' : undefined"
            @click="goTo(index)"
          >
            <img
              v-if="item.thumb"
              :src="item.thumb"
              alt=""
              class="lightbox-thumb-img"
              loading="lazy"
            />
            <span v-else class="lightbox-thumb-fallback">
              <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                <path d="M8 5v14l11-7z" />
              </svg>
            </span>
          </button>
        </div>

        <button
          ref="closeButton"
          type="button"
          class="lightbox-close"
          :aria-label="t('media.close')"
          :title="t('media.close')"
          @click="close"
        >
          ✕
        </button>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.lightbox-image {
  transform-origin: center center;
}
.lightbox-nav {
  position: absolute;
  top: 50%;
  z-index: 20;
  display: inline-flex;
  min-width: 44px;
  min-height: 44px;
  align-items: center;
  justify-content: center;
  transform: translateY(-50%);
  border: 0;
  border-radius: 9999px;
  background: rgb(0 0 0 / 0.5);
  color: #ffffff;
  cursor: pointer;
}
.lightbox-nav:hover {
  background: rgb(0 0 0 / 0.75);
}
.lightbox-nav svg {
  width: 24px;
  height: 24px;
}
.lightbox-toolbar {
  display: flex;
  align-items: center;
  gap: 0.25rem;
  margin-top: 0.6rem;
  padding: 0.15rem 0.35rem;
  border-radius: 9999px;
  background: rgb(0 0 0 / 0.5);
  color: #ffffff;
}
.lightbox-tool {
  display: inline-flex;
  min-width: 44px;
  min-height: 44px;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 9999px;
  background: transparent;
  color: inherit;
  font-size: 1.15rem;
  cursor: pointer;
}
.lightbox-tool svg {
  width: 20px;
  height: 20px;
}
.lightbox-tool:hover:not(:disabled) {
  background: rgb(255 255 255 / 0.14);
}
.lightbox-tool:disabled {
  cursor: default;
  opacity: 0.4;
}
.lightbox-zoom {
  min-width: 3rem;
  text-align: center;
  font-size: 0.72rem;
  color: #e6edf3;
}
.lightbox-thumbs {
  display: flex;
  max-width: 92vw;
  gap: 0.4rem;
  margin-top: 0.45rem;
  overflow-x: auto;
  padding: 0.15rem;
}
.lightbox-thumb {
  flex: none;
  width: 52px;
  height: 52px;
  overflow: hidden;
  padding: 0;
  border: 2px solid transparent;
  border-radius: 8px;
  background: rgb(0 0 0 / 0.4);
  cursor: pointer;
  opacity: 0.65;
}
.lightbox-thumb:hover {
  opacity: 1;
}
.lightbox-thumb.is-active {
  border-color: rgb(var(--color-accent));
  opacity: 1;
}
.lightbox-thumb-img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.lightbox-thumb-fallback {
  display: grid;
  width: 100%;
  height: 100%;
  place-items: center;
  color: #ffffff;
}
.lightbox-thumb-fallback svg {
  width: 20px;
  height: 20px;
}
.lightbox-close {
  position: absolute;
  top: 0.25rem;
  right: 0.25rem;
  z-index: 20;
  display: inline-flex;
  min-width: 44px;
  min-height: 44px;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 9999px;
  background: rgb(0 0 0 / 0.6);
  color: #ffffff;
  font-size: 1rem;
  cursor: pointer;
}
.lightbox-close:hover {
  background: rgb(0 0 0 / 0.8);
}
.lightbox-nav:focus-visible,
.lightbox-tool:focus-visible,
.lightbox-thumb:focus-visible,
.lightbox-close:focus-visible {
  outline: 2px solid rgb(var(--color-accent));
  outline-offset: 2px;
}
@media (prefers-reduced-motion: no-preference) {
  .lightbox-image {
    transition: transform 140ms ease-out;
  }
}
</style>
