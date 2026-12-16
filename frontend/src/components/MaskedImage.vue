<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useI18n } from "../lib/i18n";
import { maskAllMediaState } from "../lib/media-preference";

const props = withDefaults(
  defineProps<{
    src: string;
    alt?: string;
    href?: string;
    imgClass?: string;
  }>(),
  { alt: "", href: "", imgClass: "max-h-72 w-full object-cover" },
);

const { t } = useI18n();
const revealed = ref(false);
const hidden = computed(() => maskAllMediaState.value && !revealed.value);

watch(
  () => props.src,
  () => {
    revealed.value = false;
  },
);

watch(maskAllMediaState, (value) => {
  if (value) revealed.value = false;
});

function reveal() {
  revealed.value = true;
}
</script>

<template>
  <div class="relative overflow-hidden">
    <a
      v-if="href"
      :href="href"
      target="_blank"
      rel="noopener noreferrer"
      class="block"
      :tabindex="hidden ? -1 : undefined"
      :aria-hidden="hidden ? 'true' : undefined"
    >
      <img
        :src="src"
        :alt="alt"
        class="block transition-[filter,transform] duration-150"
        :class="[imgClass, hidden ? 'scale-105 blur-2xl saturate-75' : 'blur-0']"
        :draggable="hidden ? false : undefined"
        loading="lazy"
        decoding="async"
      />
    </a>
    <img
      v-else
      :src="src"
      :alt="alt"
      class="block transition-[filter,transform] duration-150"
      :class="[imgClass, hidden ? 'scale-105 blur-2xl saturate-75' : 'blur-0']"
      :draggable="hidden ? false : undefined"
      loading="lazy"
      decoding="async"
    />
    <button
      v-if="hidden"
      type="button"
      class="absolute inset-0 grid place-items-center bg-black/25 text-caption font-medium text-white"
      :aria-label="t('chat.maskReveal')"
      :title="t('chat.maskReveal')"
      @click.stop.prevent="reveal"
    >
      <span class="rounded-full bg-black/60 px-2.5 py-1 backdrop-blur-sm">
        ◉ {{ t("chat.maskReveal") }}
      </span>
    </button>
  </div>
</template>
