<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { api } from "../lib/api";
import { confirmDialog } from "../lib/confirm";
import { useI18n } from "../lib/i18n";
import { mediaDownloadName } from "../lib/download-name";
import { formatDateTime } from "../lib/datetime";
import MediaFileBadge from "./MediaFileBadge.vue";
import MediaLightbox from "./MediaLightbox.vue";
import MediaAudioPlayer from "./media/MediaAudioPlayer.vue";

interface MediaEntry {
  id: number;
  kind: string;
  status: string;
  url?: string;
  thumb_url?: string;
  has_thumb?: boolean;
  mime?: string | null;
  file_name?: string | null;
  size_bytes?: number | null;
  sticker_format?: string | null;
  duration?: number | null;
  has_spoiler?: boolean;
  width?: number | null;
  height?: number | null;
}

const props = defineProps<{
  id: number;
  kind: string;
  status?: string;
  hasSpoiler?: boolean;
  maskAll?: boolean;
  width?: number | null;
  height?: number | null;
  url?: string;
  thumbUrl?: string;
  hasThumb?: boolean;
  mime?: string | null;
  fileName?: string | null;
  sizeBytes?: number | null;
  stickerFormat?: string | null;
  duration?: number | null;
  media?: MediaEntry[];
  mediaIndex?: number;
}>();

const { t } = useI18n();
const revealed = ref(false);
const lightboxOpen = ref(false);
const loaded = ref(false);
const localStatus = ref(props.status ?? "ready");
const stage = ref<string>("pending");
const queuePosition = ref<number | null>(null);
const mediaError = ref<string | null>(null);
const errorCode = ref<string | null>(null);
const attempts = ref(0);
const maxAttempts = ref(0);
const nextRetryAt = ref<string | null>(null);
const retryable = ref(true);
const retrying = ref(false);
const stopping = ref(false);
const removing = ref(false);
const removed = ref(false);
let polling = false;
let statusSeq = 0;
const pollSubscribers = new Set<() => void>();
let sharedPollTimer: ReturnType<typeof setInterval> | null = null;

function subscribePoll(callback: () => void) {
  pollSubscribers.add(callback);
  if (sharedPollTimer === null) {
    sharedPollTimer = setInterval(() => {
      if (document.visibilityState === "hidden") return;
      for (const entry of pollSubscribers) entry();
    }, 5000);
  }
}

function unsubscribePoll(callback: () => void) {
  pollSubscribers.delete(callback);
  if (!pollSubscribers.size && sharedPollTimer !== null) {
    clearInterval(sharedPollTimer);
    sharedPollTimer = null;
  }
}

const pending = computed(
  () => localStatus.value !== "ready" && localStatus.value !== "failed",
);
const failed = computed(() => localStatus.value === "failed");
const stopped = computed(() => stage.value === "stopped");
const sourceUnavailable = computed(() => errorCode.value === "missing_file_id");
const retryWaiting = computed(() => stage.value === "retry_waiting");
const queued = computed(() => stage.value === "queued");
const downloading = computed(
  () => stage.value === "download" || stage.value === "transcode",
);
const showError = computed(
  () => !!mediaError.value && (failed.value || stopped.value || retryWaiting.value),
);
const nextRetryLabel = computed(() =>
  nextRetryAt.value ? formatDateTime(nextRetryAt.value) : "",
);
const retryInLabel = computed(() => {
  if (!nextRetryAt.value) return "";
  const diff = new Date(nextRetryAt.value).getTime() - Date.now();
  const minutes = Math.max(0, Math.ceil(diff / 60000));
  return t("chat.mediaRetryIn", { minutes: minutes || 1 });
});
const errorLabel = computed(() => {
  const map: Record<string, string> = {
    missing_file_id: "chat.mediaErrorMissingFile",
    quota: "chat.mediaErrorQuota",
    too_large: "chat.mediaErrorTooLarge",
    file_expired: "chat.mediaErrorExpired",
    timeout: "chat.mediaErrorTimeout",
    download_failed: "chat.mediaErrorDownload",
    unknown: "chat.mediaErrorUnknown",
  };
  if (errorCode.value && map[errorCode.value]) return t(map[errorCode.value]);
  return mediaError.value || t("chat.mediaErrorUnknown");
});
const stopLabel = computed(() =>
  downloading.value ? t("chat.mediaStopRunning") : t("chat.mediaStopRetry"),
);
const statusLabel = computed(() => {
  if (sourceUnavailable.value) return t("chat.mediaSourceUnavailable");
  if (stopped.value) return t("chat.mediaStopped");
  if (failed.value) return t("chat.mediaFailed");
  if (retryWaiting.value)
    return t("chat.mediaRetryWaiting", {
      attempt: attempts.value,
      max: maxAttempts.value,
    });
  if (queued.value) {
    return queuePosition.value
      ? t("chat.mediaStageQueuedPosition", { position: queuePosition.value })
      : t("chat.mediaStageQueued");
  }
  if (stage.value === "transcode") return t("chat.mediaStageTranscode");
  if (downloading.value) return t("chat.mediaDownloading");
  return t("chat.mediaProcessing");
});
const ready = computed(() => localStatus.value === "ready" && !!props.url);
const forceMasked = computed(
  () =>
    !!props.maskAll &&
    ["photo", "video", "animation", "video_note", "sticker"].includes(props.kind),
);
const hidden = computed(
  () => ready.value && (!!props.hasSpoiler || forceMasked.value) && !revealed.value,
);
const revealLabel = computed(() =>
  props.hasSpoiler ? t("chat.spoilerReveal") : t("chat.maskReveal"),
);
const isVideo = computed(() => ["video", "animation", "video_note"].includes(props.kind));
const isVideoPreview = computed(() => props.kind === "video");
const isLoopVideo = computed(() => ["animation", "video_note"].includes(props.kind));
const durationLabel = computed(() => formatDuration(props.duration));
const videoAriaLabel = computed(() =>
  durationLabel.value
    ? `${t("chat.videoPreview")} · ${durationLabel.value}`
    : t("chat.videoPreview"),
);
const isAudio = computed(() => ["audio", "voice"].includes(props.kind));
const isWebmSticker = computed(
  () => props.kind === "sticker" && props.stickerFormat === "webm",
);
const isTgsSticker = computed(
  () => props.kind === "sticker" && props.stickerFormat === "tgs",
);
const isImage = computed(
  () =>
    props.kind === "photo" ||
    (props.kind === "sticker" &&
      !isWebmSticker.value &&
      (!isTgsSticker.value || !!props.thumbUrl)),
);
const isFilePreview = computed(
  () =>
    props.kind === "document" &&
    !!props.hasThumb &&
    !!props.thumbUrl &&
    !isTgsSticker.value,
);
const isFile = computed(
  () =>
    !isImage.value &&
    !isVideo.value &&
    !isAudio.value &&
    !isWebmSticker.value &&
    !isFilePreview.value,
);
const src = computed(() => {
  if (isTgsSticker.value) return props.thumbUrl || "";
  return props.hasThumb && props.thumbUrl ? props.thumbUrl : props.url;
});
const lightboxSrc = computed(() => {
  if (isTgsSticker.value) return props.thumbUrl || "";
  return props.url || props.thumbUrl || "";
});

const selfEntry = computed<MediaEntry>(() => ({
  id: props.id,
  kind: props.kind,
  status: props.status ?? "ready",
  url: props.url,
  thumb_url: props.thumbUrl,
  has_thumb: props.hasThumb,
  mime: props.mime,
  file_name: props.fileName,
  size_bytes: props.sizeBytes,
  sticker_format: props.stickerFormat,
  duration: props.duration,
  has_spoiler: props.hasSpoiler,
  width: props.width,
  height: props.height,
}));

const sourceEntries = computed<MediaEntry[]>(() => {
  const list = props.media && props.media.length ? [...props.media] : [];
  if (!list.some((entry) => entry.id === props.id)) list.push(selfEntry.value);
  return list;
});

function gallerySrc(entry: MediaEntry): string {
  if (entry.kind === "sticker" && entry.sticker_format === "tgs") {
    return entry.thumb_url || "";
  }
  return entry.url || entry.thumb_url || "";
}

function isGalleryEntry(entry: MediaEntry): boolean {
  if (entry.status !== "ready" || !gallerySrc(entry)) return false;
  if (entry.has_spoiler && entry.id !== props.id) return false;
  if (entry.kind === "sticker") {
    return entry.sticker_format !== "tgs" || !!entry.thumb_url;
  }
  return ["photo", "video", "animation", "video_note"].includes(entry.kind);
}

function galleryKind(entry: MediaEntry): "image" | "video" {
  if (["video", "animation", "video_note"].includes(entry.kind)) return "video";
  if (entry.kind === "sticker" && entry.sticker_format === "webm") return "video";
  return "image";
}

const galleryItems = computed(() =>
  sourceEntries.value.filter(isGalleryEntry).map((entry) => ({
    id: entry.id,
    src: gallerySrc(entry),
    kind: galleryKind(entry),
    poster: entry.thumb_url ?? null,
    thumb:
      entry.thumb_url ||
      (galleryKind(entry) === "image" ? entry.url ?? null : null),
    alt: entry.file_name || entry.kind,
    fileName: entry.file_name ?? null,
    mime: entry.mime ?? null,
  })),
);

const lightboxIndex = computed(() => {
  const index = galleryItems.value.findIndex((item) => item.id === props.id);
  return index >= 0 ? index : 0;
});

const audioEntries = computed(() =>
  sourceEntries.value.filter(
    (entry) =>
      ["audio", "voice"].includes(entry.kind) &&
      entry.status === "ready" &&
      !!entry.url,
  ),
);
const activeAudioId = ref(props.id);
const activeAudio = computed(
  () =>
    audioEntries.value.find((entry) => entry.id === activeAudioId.value) ??
    selfEntry.value,
);
const audioPosition = computed(() =>
  Math.max(
    0,
    audioEntries.value.findIndex((entry) => entry.id === activeAudio.value.id),
  ),
);
const hasAudioQueue = computed(() => audioEntries.value.length > 1);

function formatSize(bytes?: number | null): string {
  if (!bytes || !Number.isFinite(bytes) || bytes <= 0) return "";
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let value = bytes / 1024;
  let index = 0;
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024;
    index += 1;
  }
  return `${value.toFixed(value >= 100 ? 0 : 1)} ${units[index]}`;
}

function formatDuration(seconds?: number | null): string {
  if (!seconds || !Number.isFinite(seconds) || seconds <= 0) return "";
  const total = Math.floor(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }
  return `${minutes}:${String(secs).padStart(2, "0")}`;
}

watch(
  () => props.id,
  (id) => {
    activeAudioId.value = id;
  },
);

watch(audioEntries, (entries) => {
  if (!entries.some((entry) => entry.id === activeAudioId.value)) {
    activeAudioId.value = props.id;
  }
});

function stepAudio(delta: number) {
  const entries = audioEntries.value;
  if (entries.length < 2) return;
  const next = (audioPosition.value + delta + entries.length) % entries.length;
  activeAudioId.value = entries[next].id;
}

watch(
  () => [props.id, props.url, props.thumbUrl],
  () => {
    statusSeq += 1;
    revealed.value = false;
    lightboxOpen.value = false;
    loaded.value = false;
    mediaError.value = null;
    localStatus.value = props.status ?? "ready";
    if (pending.value) startPolling();
    else stopPolling();
    if (failed.value) void refreshFailureDetail();
  },
);

watch(
  () => props.status,
  (status) => {
    localStatus.value = status ?? "ready";
    mediaError.value = null;
    if (pending.value) startPolling();
    else stopPolling();
    if (failed.value) void refreshFailureDetail();
  },
);

function stopPolling() {
  if (!polling) return;
  polling = false;
  unsubscribePoll(pollCurrent);
}

function pollCurrent() {
  if (pending.value) void refreshStatus();
}

function startPolling() {
  if (!pending.value) {
    stopPolling();
    return;
  }
  if (polling) return;
  polling = true;
  subscribePoll(pollCurrent);
}

async function refreshStatus(force = false) {
  if (!force && !pending.value) return;
  const seq = ++statusSeq;
  const mediaId = props.id;
  try {
    const data = await api.getMediaStatus(mediaId);
    if (seq !== statusSeq || mediaId !== props.id) return;
    stage.value = data.stage || data.status;
    queuePosition.value = data.queue_position ?? null;
    attempts.value = data.attempts ?? 0;
    maxAttempts.value = data.max_attempts ?? 0;
    nextRetryAt.value = data.next_retry_at ?? null;
    retryable.value = data.retryable !== false;
    mediaError.value = data.error ?? null;
    errorCode.value = data.error_code ?? null;
    const active =
      ["queued", "retry_waiting", "download", "transcode", "pending"].includes(
        stage.value,
      ) ||
      data.job_status === "pending" ||
      data.job_status === "running";
    localStatus.value = active ? "pending" : data.status;
  } catch {
    return;
  }
  if (pending.value) startPolling();
  else stopPolling();
}

async function refreshFailureDetail() {
  if (!failed.value || mediaError.value) return;
  try {
    const data = await api.getMediaStatus(props.id);
    if (data.status === "failed") mediaError.value = data.error;
  } catch {
    return;
  }
}

async function retry(force = false) {
  if (retrying.value) return;
  retrying.value = true;
  try {
    await api.retryMedia(props.id, force);
    localStatus.value = "pending";
    stage.value = "queued";
    mediaError.value = null;
    errorCode.value = null;
    startPolling();
    void refreshStatus();
  } catch {
    await refreshStatus();
  } finally {
    retrying.value = false;
  }
}

async function removePlaceholder() {
  if (removing.value) return;
  const ok = await confirmDialog({
    message: t("chat.mediaRemoveConfirm"),
    danger: true,
    confirmLabel: t("chat.mediaRemovePlaceholder"),
  });
  if (!ok) return;
  removing.value = true;
  try {
    await api.removeMedia(props.id);
    removed.value = true;
    stopPolling();
  } catch {
    await refreshStatus();
  } finally {
    removing.value = false;
  }
}

async function stopTask() {
  if (stopping.value) return;
  const ok = await confirmDialog({
    message: t("chat.mediaStopConfirm"),
    danger: true,
    confirmLabel: t("chat.mediaStopRetry"),
  });
  if (!ok) return;
  stopping.value = true;
  try {
    await api.stopMedia(props.id);
    stage.value = "stopped";
    localStatus.value = "failed";
    mediaError.value = t("chat.mediaStopped");
    stopPolling();
    void refreshStatus();
  } catch {
    await refreshStatus();
  } finally {
    stopping.value = false;
  }
}

onMounted(() => {
  if (pending.value) {
    void refreshStatus(true);
    startPolling();
  } else if (failed.value) {
    void refreshFailureDetail();
  }
});

onBeforeUnmount(() => {
  statusSeq += 1;
  stopPolling();
});

function reveal() {
  if (hidden.value) revealed.value = true;
}

function activateImage() {
  if (hidden.value) {
    revealed.value = true;
    return;
  }
  if (lightboxSrc.value) lightboxOpen.value = true;
}

</script>

<template>
  <div
    v-if="!removed"
    class="spoiler-media"
    :class="[{ 'is-hidden': hidden }, `kind-${kind}`]"
    :tabindex="hidden ? 0 : -1"
    :role="hidden ? 'button' : undefined"
    :aria-label="hidden ? revealLabel : undefined"
    @click="reveal"
    @keydown.enter.self="reveal"
    @keydown.space.self.prevent="reveal"
  >
    <template v-if="!ready">
      <div
        class="media-placeholder media-status"
        :class="{ 'is-failed': failed }"
        :role="failed ? 'alert' : 'status'"
        :aria-live="failed ? 'assertive' : 'polite'"
      >
        <span class="media-status-label">{{ statusLabel }}</span>
        <span v-if="fileName || mime" class="media-status-file">
          {{ fileName || mime }}
        </span>
        <span v-if="sizeBytes" class="media-status-size">{{ formatSize(sizeBytes) }}</span>
        <span
          v-if="showError"
          class="media-status-error"
          :title="mediaError || undefined"
        >{{ errorLabel }}</span>
        <details
          v-if="showError && mediaError && mediaError !== errorLabel"
          class="media-raw-error"
          @click.stop
        >
          <summary>{{ t("chat.mediaErrorDetail") }}</summary>
          <span>{{ mediaError }}</span>
        </details>
        <p v-if="retryWaiting" class="media-status-hint" :title="nextRetryLabel">
          {{ retryInLabel || t("chat.mediaStageQueued") }}
        </p>
        <p v-else-if="!failed && !stopped" class="media-status-hint">
          {{ t("chat.mediaPendingHint") }}
        </p>
        <div class="media-status-actions">
          <button
            v-if="queued"
            type="button"
            class="media-retry"
            :disabled="retrying"
            @click.stop="retry(true)"
          >
            {{ retrying ? t("chat.mediaRetrying") : t("chat.mediaStartNow") }}
          </button>
          <button
            v-else-if="retryWaiting"
            type="button"
            class="media-retry"
            :disabled="retrying"
            @click.stop="retry(true)"
          >
            {{ retrying ? t("chat.mediaRetrying") : t("chat.mediaRetryNow") }}
          </button>
          <button
            v-else-if="downloading"
            type="button"
            class="media-retry"
            :disabled="stopping"
            @click.stop="stopTask"
          >
            {{ stopping ? t("chat.mediaStopping") : stopLabel }}
          </button>
          <button
            v-else-if="(failed || stopped) && !sourceUnavailable"
            type="button"
            class="media-retry"
            :disabled="retrying"
            @click.stop="retry(false)"
          >
            {{ retrying ? t("chat.mediaRetrying") : t("chat.mediaRetry") }}
          </button>
          <a v-else href="/jobs" class="media-retry" @click.stop>
            {{ t("chat.mediaJobsLink") }}
          </a>
          <details class="media-more" @click.stop>
            <summary class="media-secondary">{{ t("chat.mediaMore") }}</summary>
            <div class="media-more-menu">
              <button
                v-if="queued || retryWaiting"
                type="button"
                :disabled="stopping"
                @click.stop="stopTask"
              >
                {{ stopping ? t("chat.mediaStopping") : stopLabel }}
              </button>
              <button
                v-if="failed || stopped || sourceUnavailable"
                type="button"
                :disabled="removing"
                @click.stop="removePlaceholder"
              >
                {{ removing ? t("chat.mediaStopping") : t("chat.mediaRemovePlaceholder") }}
              </button>
              <a href="/jobs" @click.stop>{{ t("chat.mediaJobsLink") }}</a>
            </div>
          </details>
        </div>
      </div>
    </template>
    <template v-else-if="isImage">
      <img
        v-if="src"
        :src="src"
        :alt="kind"
        :width="width || undefined"
        :height="height || undefined"
        class="media-el media-clickable media-fade"
        :class="{ 'is-loaded': loaded }"
        loading="lazy"
        decoding="async"
        tabindex="0"
        role="button"
        :aria-label="hidden ? revealLabel : t('media.open')"
        @load="loaded = true"
        @error="loaded = true"
        @click.stop="activateImage"
        @keydown.enter.stop.prevent="activateImage"
        @keydown.space.stop.prevent="activateImage"
      />
      <div v-else class="media-placeholder">{{ t("chat.mediaFailed") }}</div>
    </template>
    <template v-else-if="isWebmSticker">
      <video
        :src="url"
        :poster="hasThumb ? thumbUrl : undefined"
        class="media-el media-clickable"
        autoplay
        loop
        muted
        playsinline
        tabindex="0"
        :aria-label="t('media.open')"
        @click.stop="activateImage"
        @keydown.enter.stop.prevent="activateImage"
      />
    </template>
    <template v-else-if="isVideoPreview">
      <button
        type="button"
        class="video-preview media-clickable"
        :aria-label="videoAriaLabel"
        @click.stop="activateImage"
        @keydown.enter.stop.prevent="activateImage"
        @keydown.space.stop.prevent="activateImage"
      >
        <img
          v-if="hasThumb && thumbUrl"
          :src="thumbUrl"
          alt=""
          class="video-preview-img media-fade"
          :class="{ 'is-loaded': loaded }"
          loading="lazy"
          decoding="async"
          @load="loaded = true"
          @error="loaded = true"
        />
        <span v-else class="video-placeholder" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="currentColor">
            <path d="M4 5h11a1 1 0 0 1 1 1v4.1l4-2.3A1 1 0 0 1 21 8.7v6.6a1 1 0 0 1-1 .9l-4-2.3V18a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1Z" />
          </svg>
        </span>
        <span class="video-play" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="currentColor">
            <path d="M8 5v14l11-7z" />
          </svg>
        </span>
        <span v-if="durationLabel" class="video-duration tabular-nums" aria-hidden="true">
          {{ durationLabel }}
        </span>
      </button>
    </template>
    <template v-else-if="isLoopVideo">
      <video
        :src="url"
        :poster="hasThumb ? thumbUrl : undefined"
        class="media-el loop-video"
        autoplay
        loop
        muted
        playsinline
        preload="metadata"
        :aria-label="t('chat.videoPreview')"
        @loadeddata="loaded = true"
        @playing="loaded = true"
      ></video>
      <span
        v-if="!hasThumb && !loaded"
        class="video-placeholder video-placeholder-overlay"
        aria-hidden="true"
      >
        <svg viewBox="0 0 24 24" fill="currentColor">
          <path d="M4 5h11a1 1 0 0 1 1 1v4.1l4-2.3A1 1 0 0 1 21 8.7v6.6a1 1 0 0 1-1 .9l-4-2.3V18a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1Z" />
        </svg>
      </span>
    </template>
    <template v-else-if="isAudio">
      <div class="audio-block" @click.stop>
        <div v-if="hasAudioQueue" class="audio-queue">
          <button
            type="button"
            class="audio-queue-btn"
            :aria-label="t('media.queuePrev')"
            :title="t('media.queuePrev')"
            @click.stop="stepAudio(-1)"
          >
            <span aria-hidden="true">‹</span>
          </button>
          <span class="audio-queue-label tabular-nums">
            {{ audioPosition + 1 }} / {{ audioEntries.length }}
          </span>
          <button
            type="button"
            class="audio-queue-btn"
            :aria-label="t('media.queueNext')"
            :title="t('media.queueNext')"
            @click.stop="stepAudio(1)"
          >
            <span aria-hidden="true">›</span>
          </button>
        </div>
        <MediaAudioPlayer
          :key="activeAudio.id"
          :src="activeAudio.url || ''"
          :file-name="activeAudio.file_name"
          :download-name="mediaDownloadName(activeAudio)"
          :duration-hint="activeAudio.duration"
        />
      </div>
    </template>
    <template v-else-if="isFilePreview">
      <a
        class="media-el file-preview"
        :href="url || thumbUrl"
        :download="mediaDownloadName(selfEntry)"
        target="_blank"
        rel="noopener noreferrer"
        :aria-label="t('media.open')"
        @click.stop
      >
        <img
          :src="thumbUrl"
          alt=""
          class="file-preview-img media-fade"
          :class="{ 'is-loaded': loaded }"
          loading="lazy"
          @load="loaded = true"
          @error="loaded = true"
        />
        <span class="file-preview-label">{{ fileName || kind }}</span>
      </a>
    </template>
    <template v-else-if="isFile">
      <a
        class="media-el file-card"
        :href="url"
        :download="mediaDownloadName(selfEntry)"
        target="_blank"
        rel="noopener noreferrer"
        :aria-label="fileName ? `${t('media.open')}: ${fileName}` : t('media.open')"
        @click.stop
      >
        <MediaFileBadge
          :kind="kind"
          :mime="mime"
          :file-name="fileName"
          :size-bytes="sizeBytes"
        />
      </a>
    </template>

    <div v-if="hidden" class="spoiler-overlay">
      <span class="spoiler-badge">◉ {{ revealLabel }}</span>
    </div>

    <MediaLightbox
      :open="lightboxOpen"
      :items="galleryItems"
      :start-index="lightboxIndex"
      :src="lightboxSrc"
      :alt="kind"
      :kind="isWebmSticker || isVideoPreview ? 'video' : 'image'"
      :poster="thumbUrl"
      :mime="mime"
      @close="lightboxOpen = false"
    />
  </div>
</template>

<style scoped>
.spoiler-media {
  position: relative;
  overflow: hidden;
  border-radius: 12px;
  background: rgb(var(--color-panel2));
  max-width: 420px;
}
.spoiler-media.is-hidden {
  cursor: pointer;
}
.spoiler-media.is-hidden .media-el,
.spoiler-media.is-hidden .video-preview {
  pointer-events: none;
  filter: blur(22px) saturate(0.8);
  transform: scale(1.06);
}
.media-el {
  display: block;
  max-width: 100%;
  max-height: 420px;
}
.media-fade {
  opacity: 0;
}
.media-fade.is-loaded {
  opacity: 1;
}
.media-clickable {
  cursor: zoom-in;
}
.media-clickable:focus-visible,
.video-preview:focus-visible,
.media-retry:focus-visible,
.file-card:focus-visible,
.file-preview:focus-visible {
  outline: 2px solid rgb(var(--color-accent));
  outline-offset: 2px;
}
.audio-block {
  display: grid;
  gap: 0.35rem;
  width: 100%;
}
.audio-queue {
  display: flex;
  align-items: center;
  gap: 0.25rem;
  color: rgb(var(--color-muted));
}
.audio-queue-btn {
  display: inline-flex;
  min-width: 44px;
  min-height: 44px;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 9999px;
  background: transparent;
  color: rgb(var(--color-fg2));
  font-size: 1.1rem;
  cursor: pointer;
}
.audio-queue-btn:hover {
  background: rgb(var(--color-fg) / 0.08);
  color: rgb(var(--color-fg));
}
.audio-queue-btn:focus-visible {
  outline: 2px solid rgb(var(--color-accent));
  outline-offset: 2px;
}
.audio-queue-label {
  font-size: 0.72rem;
}
.media-placeholder {
  display: grid;
  place-items: center;
  min-height: 96px;
  padding: 1rem;
  color: rgb(var(--color-muted));
  font-size: 0.8rem;
}
.media-status {
  gap: 0.5rem;
  text-align: center;
}
.media-status-label {
  color: rgb(var(--color-fg2));
}
.media-status-file {
  max-width: 100%;
  overflow-wrap: anywhere;
  color: rgb(var(--color-fg2));
  font-size: 0.76rem;
}
.media-status-size {
  color: rgb(var(--color-muted));
  font-size: 0.7rem;
}
.media-status-hint {
  max-width: 22rem;
  margin: 0;
  color: rgb(var(--color-muted));
  font-size: 0.7rem;
  line-height: 1.35;
  text-align: center;
}
.media-status-link {
  color: rgb(var(--color-accent));
  font-size: 0.72rem;
  text-decoration: underline;
  text-underline-offset: 2px;
}
.media-status.is-failed .media-status-label {
  color: rgb(var(--color-muted));
}
.media-status-error {
  max-width: 100%;
  color: rgb(var(--color-muted));
  font-size: 0.7rem;
  line-height: 1.35;
  overflow-wrap: anywhere;
}
.media-status-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 0.5rem;
}
.media-more {
  position: relative;
}
.media-more > summary {
  list-style: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.media-more > summary::-webkit-details-marker {
  display: none;
}
.media-more-menu {
  position: absolute;
  right: 0;
  bottom: calc(100% + 0.35rem);
  z-index: 5;
  min-width: 12rem;
  display: grid;
  gap: 0.15rem;
  padding: 0.35rem;
  border: 1px solid rgb(var(--color-line));
  border-radius: 0.75rem;
  background: rgb(var(--color-panel));
  box-shadow: 0 12px 32px -16px rgb(var(--color-shadow) / 0.7);
  text-align: left;
}
.media-more-menu button,
.media-more-menu a {
  display: block;
  width: 100%;
  padding: 0.55rem 0.65rem;
  border: 0;
  border-radius: 0.5rem;
  background: transparent;
  color: rgb(var(--color-fg2));
  font-size: 0.75rem;
  text-align: left;
  cursor: pointer;
}
.media-more-menu button:hover,
.media-more-menu a:hover {
  background: rgb(var(--color-fg) / 0.07);
  color: rgb(var(--color-fg));
}
.media-raw-error {
  color: rgb(var(--color-muted));
  font-size: 0.7rem;
  text-align: center;
}
.media-raw-error summary {
  cursor: pointer;
}
.media-retry,
.media-secondary {
  min-height: 44px;
  border-radius: 9999px;
  padding: 0 0.85rem;
  font-size: 0.75rem;
  cursor: pointer;
}
.media-retry {
  border: 1px solid rgb(var(--color-accent) / 0.5);
  background: rgb(var(--color-accent) / 0.12);
  color: rgb(var(--color-accent));
}
.media-secondary {
  border: 1px solid rgb(var(--color-line));
  background: transparent;
  color: rgb(var(--color-fg2));
}
.media-secondary:hover:not(:disabled) {
  border-color: rgb(var(--color-accent));
  color: rgb(var(--color-accent));
}
.media-secondary:disabled {
  cursor: default;
  opacity: 0.6;
}
.media-retry:hover:not(:disabled) {
  border-color: rgb(var(--color-accent));
  color: rgb(var(--color-accent));
}
.media-retry:disabled {
  cursor: default;
  opacity: 0.6;
}
.video-preview {
  position: relative;
  display: inline-block;
  min-width: 44px;
  min-height: 44px;
  max-width: 100%;
  overflow: hidden;
  padding: 0;
  border: 0;
  border-radius: 12px;
  background: rgb(var(--color-panel2));
  color: inherit;
  text-align: left;
}
.video-preview-img {
  display: block;
  max-width: 100%;
  max-height: 420px;
  object-fit: cover;
}
.video-placeholder {
  display: grid;
  min-width: 220px;
  min-height: 150px;
  place-items: center;
  background: rgb(var(--color-panel2));
  color: rgb(var(--color-muted));
}
.video-placeholder svg {
  width: 36px;
  height: 36px;
  opacity: 0.75;
}
.video-placeholder-overlay {
  position: absolute;
  inset: 0;
  min-width: 0;
  min-height: 0;
  pointer-events: none;
}
.loop-video {
  width: 100%;
  object-fit: cover;
}
.video-play {
  position: absolute;
  top: 50%;
  left: 50%;
  display: grid;
  width: 56px;
  height: 56px;
  place-items: center;
  transform: translate(-50%, -50%);
  border-radius: 9999px;
  background: rgba(10, 14, 20, 0.55);
  color: #ffffff;
  pointer-events: none;
}
.video-play svg {
  width: 24px;
  height: 24px;
  margin-left: 2px;
}
.video-duration {
  position: absolute;
  right: 0.45rem;
  bottom: 0.45rem;
  padding: 0.1rem 0.4rem;
  border-radius: 9999px;
  background: rgba(10, 14, 20, 0.72);
  color: #ffffff;
  font-size: 0.7rem;
  pointer-events: none;
}
.file-card {
  min-width: 220px;
  padding: 0.8rem;
  border: 0;
  border-radius: 12px;
  background: rgb(var(--color-panel2));
  color: inherit;
  text-align: left;
}
.file-preview {
  position: relative;
  min-width: 180px;
  max-width: 320px;
  overflow: hidden;
  border: 0;
  border-radius: 12px;
  background: rgb(var(--color-panel2));
  color: inherit;
  padding: 0;
  text-align: left;
}
.file-preview-img {
  display: block;
  width: 100%;
  max-height: 220px;
  object-fit: cover;
}
.file-preview-label {
  display: block;
  max-width: 100%;
  overflow: hidden;
  padding: 0.35rem 0.6rem;
  color: rgb(var(--color-muted));
  font-size: 0.7rem;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.spoiler-overlay {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  background: rgba(10, 14, 20, 0.18);
}
.spoiler-badge {
  padding: 0.35rem 0.7rem;
  border-radius: 9999px;
  background: rgba(10, 14, 20, 0.72);
  color: #e6edf3;
  font-size: 0.75rem;
}
@media (prefers-reduced-motion: no-preference) {
  .media-el,
  .video-preview {
    transition: filter 160ms ease, transform 160ms ease, opacity 240ms ease;
  }
  .file-preview-img,
  .video-preview-img {
    transition: opacity 240ms ease;
  }
}
</style>
