<script setup lang="ts">
withDefaults(defineProps<{ label: string; sticky?: boolean }>(), { sticky: true });
</script>

<template>
  <div
    class="z-10 flex select-none justify-center py-2"
    :class="{ 'sticky top-2': sticky }"
    role="separator"
    :aria-label="label"
  >
    <span
      class="rounded-full border border-line/50 bg-panel/80 px-3 py-1 text-caption font-medium leading-none text-muted shadow-depth-card backdrop-blur-md"
    >
      {{ label }}
    </span>
  </div>
</template>
