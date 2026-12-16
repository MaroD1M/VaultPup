<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { useI18n } from "../../lib/i18n";

const props = withDefaults(
  defineProps<{
    src: string;
    fileName?: string | null;
    downloadName?: string | null;
    durationHint?: number | null;
  }>(),
  {
    fileName: "",
    downloadName: "",
    durationHint: 0,
  },
);

const { t } = useI18n();
const audioEl = ref<HTMLAudioElement | null>(null);
const playing = ref(false);
const currentTime = ref(0);
const duration = ref(props.durationHint && props.durationHint > 0 ? props.durationHint : 0);
const rate = ref(1);
const muted = ref(false);
const failed = ref(false);
const speeds = [1, 1.25, 1.5, 2];

const progressMax = computed(() => (duration.value > 0 ? duration.value : 0));
const rateLabel = computed(() => `${rate.value}×`);

watch(
  () => props.src,
  () => {
    playing.value = false;
    currentTime.value = 0;
    duration.value = props.durationHint && props.durationHint > 0 ? props.durationHint : 0;
    rate.value = 1;
    muted.value = false;
    failed.value = false;
  },
);

function formatTime(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return "0:00";
  const total = Math.floor(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }
  return `${minutes}:${String(secs).padStart(2, "0")}`;
}

async function togglePlay() {
  const el = audioEl.value;
  if (!el || failed.value) return;
  if (el.paused) {
    try {
      await el.play();
    } catch {
      playing.value = false;
    }
  } else {
    el.pause();
  }
}

function onLoadedMetadata() {
  const el = audioEl.value;
  const value = el?.duration ?? 0;
  duration.value =
    Number.isFinite(value) && value > 0
      ? value
      : props.durationHint && props.durationHint > 0
        ? props.durationHint
        : 0;
  if (el) el.playbackRate = rate.value;
}

function onTimeUpdate() {
  currentTime.value = audioEl.value?.currentTime ?? 0;
}

function onSeek(event: Event) {
  const value = Number((event.target as HTMLInputElement).value);
  currentTime.value = value;
  if (audioEl.value) audioEl.value.currentTime = value;
}

function cycleSpeed() {
  const index = speeds.indexOf(rate.value);
  rate.value = speeds[(index + 1) % speeds.length];
  if (audioEl.value) audioEl.value.playbackRate = rate.value;
}

function toggleMute() {
  const el = audioEl.value;
  if (!el) return;
  el.muted = !el.muted;
  muted.value = el.muted;
}

function download() {
  if (!props.src) return;
  const link = document.createElement("a");
  link.href = props.src;
  link.download = props.downloadName || props.fileName || "audio";
  document.body.appendChild(link);
  link.click();
  link.remove();
}

function onError() {
  failed.value = true;
  playing.value = false;
}

onBeforeUnmount(() => {
  audioEl.value?.pause();
});
</script>

<template>
  <div class="audio-player">
    <audio
      ref="audioEl"
      class="audio-src"
      :src="src"
      preload="metadata"
      @play="playing = true"
      @pause="playing = false"
      @ended="playing = false"
      @loadedmetadata="onLoadedMetadata"
      @timeupdate="onTimeUpdate"
      @error="onError"
    ></audio>

    <div class="audio-main">
      <button
        type="button"
        class="audio-btn audio-play"
        :aria-label="playing ? t('media.pause') : t('media.play')"
        @click="togglePlay"
      >
        <svg
          v-if="playing"
          class="audio-icon"
          viewBox="0 0 24 24"
          fill="currentColor"
          aria-hidden="true"
        >
          <path d="M7 5h4v14H7zM13 5h4v14h-4z" />
        </svg>
        <svg
          v-else
          class="audio-icon"
          viewBox="0 0 24 24"
          fill="currentColor"
          aria-hidden="true"
        >
          <path d="M8 5v14l11-7z" />
        </svg>
      </button>

      <div class="audio-track">
        <input
          class="audio-seek"
          type="range"
          min="0"
          :max="progressMax"
          step="0.1"
          :value="currentTime"
          :disabled="progressMax <= 0"
          :aria-label="t('media.seek')"
          :aria-valuetext="`${formatTime(currentTime)} / ${formatTime(duration)}`"
          @input="onSeek"
        />
        <div class="audio-meta">
          <span class="tabular-nums">{{ formatTime(currentTime) }}</span>
          <span class="tabular-nums">{{ formatTime(duration) }}</span>
        </div>
      </div>

      <button
        type="button"
        class="audio-btn audio-rate"
        :aria-label="t('media.speed')"
        :title="t('media.speed')"
        @click="cycleSpeed"
      >
        {{ rateLabel }}
      </button>

      <button
        type="button"
        class="audio-btn"
        :aria-label="muted ? t('media.unmute') : t('media.mute')"
        :title="muted ? t('media.unmute') : t('media.mute')"
        @click="toggleMute"
      >
        <svg
          v-if="muted"
          class="audio-icon"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.8"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <path d="M4 9v6h4l5 4V5L8 9z" />
          <path d="m17 9 4 6M21 9l-4 6" />
        </svg>
        <svg
          v-else
          class="audio-icon"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.8"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <path d="M4 9v6h4l5 4V5L8 9z" />
          <path d="M16 9a4 4 0 0 1 0 6" />
        </svg>
      </button>
    </div>

    <div class="audio-footer">
      <span class="audio-name">{{ fileName || t("chat.openMedia") }}</span>
      <div class="audio-actions">
        <a
          class="audio-btn"
          :href="src"
          target="_blank"
          rel="noopener noreferrer"
          :aria-label="t('chat.openMedia')"
          :title="t('chat.openMedia')"
        >
          <svg
            class="audio-icon"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linecap="round"
            stroke-linejoin="round"
            aria-hidden="true"
          >
            <path d="M14 4h6v6M20 4 10 14" />
            <path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" />
          </svg>
        </a>
        <button
          type="button"
          class="audio-btn"
          :aria-label="t('chat.downloadMedia')"
          :title="t('chat.downloadMedia')"
          @click="download"
        >
          <svg
            class="audio-icon"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linecap="round"
            stroke-linejoin="round"
            aria-hidden="true"
          >
            <path d="M12 3v12m0 0 4-4m-4 4-4-4M4 19h16" />
          </svg>
        </button>
      </div>
    </div>

    <p v-if="failed" class="audio-error">{{ t("chat.mediaFailed") }}</p>
  </div>
</template>

<style scoped>
.audio-player {
  min-width: 240px;
  max-width: 100%;
  border: 1px solid rgb(var(--color-line));
  border-radius: 12px;
  background: rgb(var(--color-panel2));
  padding: 0.6rem;
  color: rgb(var(--color-fg2));
}
.audio-src {
  display: none;
}
.audio-main {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}
.audio-btn {
  display: inline-flex;
  min-width: 44px;
  min-height: 44px;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 9999px;
  background: transparent;
  color: rgb(var(--color-fg2));
  cursor: pointer;
}
.audio-btn:hover {
  background: rgb(var(--color-fg) / 0.08);
  color: rgb(var(--color-fg));
}
.audio-btn:focus-visible {
  outline: 2px solid rgb(var(--color-accent));
  outline-offset: 2px;
}
.audio-play {
  flex: none;
  background: rgb(var(--color-accent) / 0.16);
  color: rgb(var(--color-accent));
}
.audio-rate {
  flex: none;
  width: auto;
  padding: 0 0.65rem;
  font-size: 0.75rem;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.audio-icon {
  width: 20px;
  height: 20px;
}
.audio-track {
  display: grid;
  flex: 1;
  min-width: 0;
  gap: 0.2rem;
}
.audio-seek {
  width: 100%;
  min-height: 44px;
  margin: 0;
  accent-color: rgb(var(--color-accent));
  cursor: pointer;
}
.audio-seek:disabled {
  cursor: default;
  opacity: 0.55;
}
.audio-seek:focus-visible {
  outline: 2px solid rgb(var(--color-accent));
  outline-offset: 2px;
}
.audio-meta {
  display: flex;
  justify-content: space-between;
  color: rgb(var(--color-muted));
  font-size: 0.7rem;
}
.audio-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  margin-top: 0.25rem;
}
.audio-name {
  min-width: 0;
  overflow: hidden;
  color: rgb(var(--color-muted));
  font-size: 0.72rem;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.audio-actions {
  display: flex;
  flex: none;
  align-items: center;
}
.audio-error {
  margin: 0.35rem 0 0;
  color: rgb(var(--color-muted));
  font-size: 0.75rem;
}
@media (max-width: 360px) {
  .audio-main {
    flex-wrap: wrap;
  }
  .audio-track {
    flex-basis: 100%;
    order: 3;
  }
}
</style>
