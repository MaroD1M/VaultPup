<script setup lang="ts">
defineProps<{ label: string }>();
</script>

<template>
  <div
    class="sticky top-2 z-10 flex select-none justify-center py-2"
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
