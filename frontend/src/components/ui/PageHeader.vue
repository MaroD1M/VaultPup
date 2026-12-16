<script setup lang="ts">
import { inject } from "vue";
import { MobileNavKey } from "../../lib/mobile-nav";
import { useI18n } from "../../lib/i18n";
import IconButton from "./IconButton.vue";

withDefaults(
  defineProps<{
    title: string;
    subtitle?: string;
    back?: boolean;
    backLabel?: string;
    variant?: "default" | "chat";
  }>(),
  { subtitle: "", back: false, backLabel: "Back", variant: "default" },
);

defineEmits<{ (event: "back"): void }>();

const openMobileNav = inject(MobileNavKey, null);
const { t } = useI18n();

function openMenu(event: MouseEvent) {
  openMobileNav?.(event.currentTarget as HTMLElement);
}
</script>

<template>
  <header
    class="sticky top-0 z-30 shrink-0 border-b border-line/50 bg-panel/80 backdrop-blur-xl"
    :class="variant === 'chat' ? 'px-3 py-2 sm:px-4' : 'px-4 py-3 sm:px-6 sm:py-3.5'"
  >
    <div class="flex min-w-0 items-center gap-2">
      <IconButton
        v-if="openMobileNav"
        class="md:hidden"
        icon="menu"
        :label="t('nav.openMenuShort')"
        :size="19"
        @click="openMenu"
      />
      <IconButton
        v-if="back"
        :class="variant === 'chat' ? 'md:hidden' : ''"
        icon="arrow-left"
        :label="backLabel"
        @click="$emit('back')"
      />
      <div class="flex min-w-0 flex-1 items-center gap-2.5">
        <div v-if="$slots.leading" class="shrink-0">
          <slot name="leading" />
        </div>
        <div class="min-w-0 flex-1">
          <h1
            class="truncate font-semibold tracking-[-0.015em] text-fg"
            :class="variant === 'chat' ? 'text-heading leading-5' : 'text-title'"
          >
            {{ title }}
          </h1>
          <p
            v-if="subtitle || $slots.subtitle"
            class="mt-0.5 truncate text-meta text-muted"
            :class="variant === 'chat' ? 'text-caption leading-4' : ''"
          >
            <slot name="subtitle">{{ subtitle }}</slot>
          </p>
        </div>
      </div>
      <div v-if="$slots.actions" class="flex shrink-0 items-center gap-1">
        <slot name="actions" />
      </div>
    </div>
    <div v-if="$slots.filters" class="mt-3">
      <slot name="filters" />
    </div>
  </header>
</template>
