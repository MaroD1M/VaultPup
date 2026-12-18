<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from "vue";
import { registerSW } from "virtual:pwa-register";
import { useI18n } from "../lib/i18n";

const { t } = useI18n();
const needRefresh = ref(false);
let updateSW: ((reloadPage?: boolean) => Promise<void>) | null = null;

onMounted(() => {
  updateSW = registerSW({
    immediate: true,
    onNeedRefresh() {
      needRefresh.value = true;
    },
  });
});

onBeforeUnmount(() => {
  updateSW = null;
});

async function reload() {
  needRefresh.value = false;
  if (updateSW) await updateSW(true);
  else window.location.reload();
}
</script>

<template>
  <div
    v-if="needRefresh"
    class="keyboard-lift fixed inset-x-4 bottom-20 z-[75] mx-auto flex max-w-md items-center gap-2 rounded-2xl border border-line/60 bg-panel px-3 py-2 text-body shadow-depth-overlay sm:bottom-6"
    role="status"
    aria-live="polite"
  >
    <span class="min-w-0 flex-1">{{ t("pwa.updateAvailable") }}</span>
    <button type="button" class="btn-primary" @click="reload">
      {{ t("pwa.updateReload") }}
    </button>
    <button type="button" class="btn-ghost" @click="needRefresh = false">
      {{ t("pwa.updateLater") }}
    </button>
  </div>
</template>
