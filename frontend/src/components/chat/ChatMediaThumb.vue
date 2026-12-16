<script setup lang="ts">
import { computed, ref } from "vue";
import { maskAllMediaState } from "../../lib/media-preference";
import AppIcon from "../ui/AppIcon.vue";

const props = withDefaults(
  defineProps<{
    src: string | null;
    kind: string;
    hasSpoiler?: boolean;
    label?: string;
  }>(),
  { hasSpoiler: false, label: "" },
);

const failed = ref(false);
const masked = computed(
  () =>
    props.hasSpoiler ||
    (maskAllMediaState.value &&
      ["photo", "video", "animation", "video_note"].includes(props.kind)),
);
</script>

<template>
  <button
    type="button"
    class="relative aspect-square w-full overflow-hidden rounded-lg border border-line/60 bg-panel2 text-muted transition-[filter] duration-150 hover:brightness-110 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
    :aria-label="label || kind"
    :title="label || kind"
  >
    <img
      v-if="src && !failed"
      :src="src"
      alt=""
      class="h-full w-full object-cover"
      loading="lazy"
      decoding="async"
      @error="failed = true"
    />
    <span v-else class="grid h-full w-full place-items-center">
      <AppIcon name="inbox" :size="16" />
    </span>
    <span
      v-if="masked"
      class="absolute inset-0 grid place-items-center bg-black/35 text-micro font-semibold text-white backdrop-blur-[2px]"
      aria-hidden="true"
    >
      ◉
    </span>
  </button>
</template>
