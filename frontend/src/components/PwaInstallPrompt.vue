<script setup lang="ts">
import { onBeforeUnmount, onMounted } from "vue";
import { useI18n } from "../lib/i18n";
import {
  dismissInstall,
  initPwaInstall,
  installAvailable,
  promptBusy,
  promptInstall,
} from "../lib/pwa";
import { useSelectionStore } from "../stores/selection";
import AppIcon from "./ui/AppIcon.vue";

const { t } = useI18n();
const selection = useSelectionStore();
let cleanup: (() => void) | undefined;

onMounted(() => {
  cleanup = initPwaInstall();
});

onBeforeUnmount(() => {
  cleanup?.();
  cleanup = undefined;
});

function install() {
  void promptInstall();
}
</script>

<template>
  <section
    v-if="installAvailable && !selection.active"
    class="pwa-prompt rounded-2xl border border-line/60 bg-panel/95 p-3 shadow-depth-overlay backdrop-blur"
    role="region"
    :aria-label="t('pwa.installTitle')"
  >
    <div class="flex items-start gap-2.5">
      <span class="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-accent/15 text-accent">
        <AppIcon name="share" :size="17" />
      </span>
      <div class="min-w-0 flex-1">
        <p class="text-body font-semibold text-fg">{{ t("pwa.installTitle") }}</p>
        <p class="mt-0.5 text-meta text-muted">{{ t("pwa.installHint") }}</p>
      </div>
      <button
        type="button"
        class="icon-btn pwa-close -mr-1 -mt-1 shrink-0"
        :aria-label="t('pwa.dismiss')"
        :title="t('pwa.dismiss')"
        @click="dismissInstall"
      >
        <AppIcon name="close" :size="16" />
      </button>
    </div>
    <button
      type="button"
      class="btn-primary pwa-install mt-2.5 w-full"
      :disabled="promptBusy"
      :aria-busy="promptBusy || undefined"
      @click="install"
    >
      <AppIcon name="share" :size="15" />
      {{ t("pwa.install") }}
    </button>
  </section>
</template>

<style scoped>
.pwa-prompt {
  position: fixed;
  left: 0.75rem;
  right: 0.75rem;
  bottom: calc(56px + var(--safe-bottom) + var(--keyboard-inset, 0px) + 12px);
  z-index: 30;
}

.pwa-close {
  min-height: 44px;
  min-width: 44px;
}

.pwa-install {
  min-height: 44px;
}

@media (min-width: 768px) {
  .pwa-prompt {
    left: auto;
    right: 1.5rem;
    bottom: calc(1.5rem + var(--safe-bottom));
    width: 22rem;
  }
}
</style>
