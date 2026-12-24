<script setup lang="ts">
import BrandLockup from "./brand/BrandLockup.vue";
import { useI18n } from "../lib/i18n";

defineProps<{ label: string }>();

const { t, locale, setLocale } = useI18n();
</script>

<template>
  <div class="safe-frame relative isolate min-h-full overflow-hidden bg-bg text-fg">
    <div class="public-atmosphere" aria-hidden="true"></div>

    <header class="public-header relative z-10 border-b border-line/50">
      <div class="public-container mx-auto flex flex-wrap items-center gap-2 px-4 py-3">
        <span class="public-brand inline-flex">
          <BrandLockup :size="22" compact />
        </span>
        <span class="chip px-2 py-0 text-caption">{{ label }}</span>
        <div
          class="ml-auto flex items-center gap-1 rounded-lg bg-panel2 p-1"
          :aria-label="t('nav.language')"
        >
          <button
            type="button"
            class="public-lang-btn rounded-md px-2 py-1 text-meta transition-colors"
            :class="locale === 'zh' ? 'bg-panel text-fg shadow-sm' : 'text-muted hover:text-fg'"
            :aria-pressed="locale === 'zh'"
            @click="setLocale('zh')"
          >
            中文
          </button>
          <button
            type="button"
            class="public-lang-btn rounded-md px-2 py-1 text-meta transition-colors"
            :class="locale === 'en' ? 'bg-panel text-fg shadow-sm' : 'text-muted hover:text-fg'"
            :aria-pressed="locale === 'en'"
            @click="setLocale('en')"
          >
            EN
          </button>
        </div>
      </div>
    </header>

    <main class="public-container public-main relative z-10 mx-auto px-4 py-5 sm:py-8">
      <slot />
    </main>
    <slot name="overlay" />
  </div>
</template>
