<script setup lang="ts">
import { computed, ref, watch } from "vue";
import AppIcon from "./ui/AppIcon.vue";
import BrandMark from "./brand/BrandMark.vue";
import { getAvatarAvailability, setAvatarAvailability } from "../lib/avatar-cache";

const props = withDefaults(
  defineProps<{
    kind: "chat" | "user" | "profile" | "guest";
    id: number | string;
    name?: string | null;
    size?: number;
    src?: string | null;
  }>(),
  { name: "", size: 24, src: null },
);

const failed = ref(false);
const available = ref<boolean | null>(null);

const imageSrc = computed(
  () =>
    props.src ||
    (props.kind === "profile" || props.kind === "guest"
      ? ""
      : `/api/avatars/${props.kind}/${props.id}`),
);

async function probe() {
  failed.value = false;
  available.value = null;
  if (props.src) {
    available.value = true;
    return;
  }
  if (props.kind === "profile" || props.kind === "guest") {
    available.value = false;
    return;
  }
  const key = `${props.kind}:${props.id}`;
  const cached = getAvatarAvailability(key);
  if (cached !== undefined) {
    available.value = cached;
    return;
  }
  try {
    const response = await fetch(imageSrc.value, {
      method: "HEAD",
      credentials: "include",
    });
    const ok = response.ok && response.headers.get("X-Avatar-Available") !== "0";
    setAvatarAvailability(key, ok);
    available.value = ok;
  } catch {
    available.value = false;
  }
}

const initials = computed(() => {
  const value = (props.name || "").trim();
  if (!value) return "";
  const parts = value.split(/\s+/).filter(Boolean);
  const letters = parts
    .slice(0, 2)
    .map((part) => Array.from(part)[0] || "")
    .join("");
  return letters.toUpperCase();
});

const boxStyle = computed(() => ({
  width: `${props.size}px`,
  height: `${props.size}px`,
  fontSize: `${Math.max(9, Math.round(props.size * 0.4))}px`,
}));

watch(
  () => [props.kind, props.id, props.src],
  () => {
    void probe();
  },
  { immediate: true },
);
</script>

<template>
  <span
    class="inline-flex shrink-0 select-none items-center justify-center overflow-hidden rounded-full border border-line/70 bg-panel2 text-muted"
    :style="boxStyle"
    :title="name || undefined"
    aria-hidden="true"
  >
    <img
      v-if="available === true && !failed"
      :src="imageSrc"
      alt=""
      class="h-full w-full object-cover"
      loading="lazy"
      decoding="async"
      @error="failed = true"
    />
    <BrandMark
      v-else-if="kind === 'profile'"
      :size="Math.max(14, Math.round(size * 0.66))"
    />
    <span v-else-if="initials" class="font-semibold leading-none">{{ initials }}</span>
    <AppIcon
      v-else
      :name="kind === 'chat' ? 'inbox' : 'access'"
      :size="Math.max(12, Math.round(size * 0.62))"
    />
  </span>
</template>
