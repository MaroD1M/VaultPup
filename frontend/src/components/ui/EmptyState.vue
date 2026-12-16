<script setup lang="ts">
import AppIcon from "./AppIcon.vue";

withDefaults(
  defineProps<{
    icon?: string;
    title: string;
    hint?: string;
  }>(),
  { icon: "inbox", hint: "" },
);
</script>

<template>
  <div class="mx-auto flex max-w-sm flex-col items-center px-6 py-14 text-center">
    <div class="relative mb-4 grid h-14 w-14 place-items-center rounded-2xl border border-line/60 bg-panel2/70 text-muted shadow-depth-card">
      <span class="absolute inset-0 rounded-2xl bg-accent/5" aria-hidden="true"></span>
      <AppIcon :name="icon" :size="24" class="relative" />
    </div>
    <p class="text-body font-semibold text-fg">{{ title }}</p>
    <p v-if="hint" class="mt-1.5 text-meta leading-5 text-muted">{{ hint }}</p>
    <div v-if="$slots.default" class="mt-5">
      <slot />
    </div>
  </div>
</template>
