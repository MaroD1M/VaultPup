<script setup lang="ts">
import BrandMark from "./BrandMark.vue";

withDefaults(
  defineProps<{
    size?: number;
    subtitle?: string;
    compact?: boolean;
  }>(),
  { size: 30, compact: false },
);
</script>

<template>
  <span
    class="brand-lockup"
    :class="{ 'brand-lockup--compact': compact }"
    role="img"
    :aria-label="subtitle ? `VaultPup, ${subtitle}` : 'VaultPup'"
  >
    <span class="brand-lockup__mark text-accent"><BrandMark :size="size" /></span>
    <span class="brand-lockup__text">
      <span class="brand-lockup__name">VaultPup</span>
      <span v-if="subtitle" class="brand-lockup__subtitle">{{ subtitle }}</span>
    </span>
  </span>
</template>

<style scoped>
.brand-lockup {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  color: inherit;
  line-height: 1;
  vertical-align: middle;
}

.brand-lockup__mark {
  display: inline-flex;
}

.brand-lockup__text {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 3px;
}

.brand-lockup__name {
  font-size: 18px;
  font-weight: 600;
  letter-spacing: -0.02em;
  white-space: nowrap;
  color: inherit;
}

.brand-lockup__subtitle {
  overflow: hidden;
  max-width: 22ch;
  font-size: 11px;
  font-weight: 500;
  line-height: 1.2;
  white-space: nowrap;
  text-overflow: ellipsis;
  color: inherit;
  opacity: 0.6;
}

.brand-lockup--compact {
  gap: 8px;
}

.brand-lockup--compact .brand-lockup__name {
  font-size: 15px;
  letter-spacing: -0.015em;
}

.brand-lockup--compact .brand-lockup__subtitle {
  font-size: 10px;
}
</style>
