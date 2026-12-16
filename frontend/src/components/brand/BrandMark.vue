<script setup lang="ts">
withDefaults(
  defineProps<{
    size?: number;
    decorative?: boolean;
  }>(),
  { size: 24, decorative: true },
);
</script>

<template>
  <svg
    class="brand-mark"
    :width="size"
    :height="size"
    viewBox="0 0 128 128"
    xmlns="http://www.w3.org/2000/svg"
    fill="none"
    focusable="false"
    :role="decorative ? undefined : 'img'"
    :aria-hidden="decorative ? 'true' : undefined"
    :aria-label="decorative ? undefined : 'VaultPup'"
  >
    <path fill="#E58A3A" d="M37 50C30 42 23 24 30 19c5-4 15 7 25 16Z" />
    <path fill="#E58A3A" d="M91 50c7-8 14-26 7-31-5-4-15 7-25 16Z" />
    <path fill="#F9D3A8" d="M38 45 33 26l14 12Z" />
    <path fill="#F9D3A8" d="M90 45 95 26 81 38Z" />
    <path fill="#F4A261" d="M64 26c-23 0-38 18-38 42 0 25 16 44 38 44s38-19 38-44c0-24-15-42-38-42Z" />
    <ellipse fill="#F08A7A" opacity=".45" cx="38" cy="82" rx="7.5" ry="4.2" />
    <ellipse fill="#F08A7A" opacity=".45" cx="90" cy="82" rx="7.5" ry="4.2" />
    <ellipse fill="#FFF3E2" cx="64" cy="89" rx="28" ry="20.5" />
    <ellipse fill="#2B2118" cx="46" cy="65" rx="6" ry="8" />
    <ellipse fill="#2B2118" cx="82" cy="65" rx="6" ry="8" />
    <circle fill="#FFFFFF" cx="44" cy="61.8" r="2.1" />
    <circle fill="#FFFFFF" cx="80" cy="61.8" r="2.1" />
    <circle fill="#FFFFFF" cx="48.4" cy="68.4" r="1" />
    <circle fill="#FFFFFF" cx="84.4" cy="68.4" r="1" />
    <ellipse fill="#F6C89A" cx="46" cy="51" rx="7" ry="3.1" />
    <ellipse fill="#F6C89A" cx="82" cy="51" rx="7" ry="3.1" />
    <path fill="#2B2118" d="M64 80c-4.6 0-8 2.6-8 5.8 0 2.9 2.8 5.2 8 5.2s8-2.3 8-5.2C72 82.6 68.6 80 64 80Z" />
    <path d="M64 91v4" stroke="#2B2118" stroke-width="2.8" stroke-linecap="round" />
    <path d="M64 95c-1.7 4.2-6 5.7-10 4M64 95c1.7 4.2 6 5.7 10 4" stroke="#2B2118" stroke-width="2.8" stroke-linecap="round" />
  </svg>
</template>

<style scoped>
.brand-mark {
  display: block;
  flex: none;
  overflow: visible;
}
</style>
