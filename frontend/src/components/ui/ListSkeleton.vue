<script setup lang="ts">
withDefaults(
  defineProps<{
    variant?: "messages" | "rows";
    count?: number;
    label?: string;
  }>(),
  { variant: "rows", count: 3, label: "Loading" },
);
</script>

<template>
  <div role="status" aria-live="polite" :aria-label="label">
    <span class="sr-only">{{ label }}</span>
    <div v-if="variant === 'messages'" class="mx-auto max-w-2xl space-y-3">
      <div
        v-for="index in count"
        :key="index"
        class="max-w-2xl rounded-2xl rounded-tl-md border border-line/40 bg-panel2/35 px-4 py-3"
      >
        <div class="skeleton-block h-3 w-40 rounded"></div>
        <div v-if="index !== 2" class="skeleton-block mt-3 h-36 w-72 max-w-full rounded-xl"></div>
        <div class="skeleton-block mt-3 h-3 w-4/5 rounded"></div>
        <div class="skeleton-block mt-2 h-3 w-1/2 rounded"></div>
      </div>
    </div>
    <div v-else class="mx-auto max-w-2xl space-y-3">
      <div
        v-for="index in count"
        :key="index"
        class="rounded-2xl rounded-tl-md border border-line/40 bg-panel2/35 px-4 py-4"
      >
        <div class="skeleton-block h-3 w-36 rounded"></div>
        <div class="skeleton-block mt-3 h-3 w-full rounded"></div>
        <div class="skeleton-block mt-2 h-3 w-2/3 rounded"></div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.skeleton-block {
  position: relative;
  overflow: hidden;
  background-color: rgb(var(--color-panel2));
}
@media (prefers-reduced-motion: no-preference) {
  .skeleton-block::after {
    position: absolute;
    inset: 0;
    content: "";
    transform: translateX(-100%);
    background-image: linear-gradient(
      90deg,
      transparent,
      rgb(var(--color-fg) / 0.08),
      transparent
    );
    animation: skeleton-shimmer 1.5s ease-in-out infinite;
    will-change: transform;
  }
  @keyframes skeleton-shimmer {
    100% {
      transform: translateX(100%);
    }
  }
}
</style>
