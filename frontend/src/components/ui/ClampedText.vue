<script setup lang="ts">
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  useId,
  useSlots,
  watch,
} from "vue";
import { useI18n } from "../../lib/i18n";
import { observeResize } from "../../lib/resize-observer";
import AppIcon from "./AppIcon.vue";

const props = withDefaults(
  defineProps<{
    text: string;
    lines?: number;
    query?: string;
    defaultExpanded?: boolean;
  }>(),
  { lines: 6, query: "", defaultExpanded: false },
);

const emit = defineEmits<{ (e: "expanded", value: boolean): void }>();
const { t } = useI18n();
const slots = useSlots();
const withSlot = computed(() => Boolean(slots.default));
const root = ref<HTMLElement | null>(null);
const textEl = ref<HTMLElement | null>(null);
const manualExpanded = ref(props.defaultExpanded);
const autoExpanded = ref(false);
const overflowing = ref(false);
const textId = useId();

const expanded = computed(() => manualExpanded.value || autoExpanded.value);

function matchesQuery(query: string): boolean {
  const term = query.trim().toLowerCase();
  return Boolean(term && props.text.toLowerCase().includes(term));
}

function measure() {
  const element = textEl.value;
  if (!element) return;
  const lineHeight = Number.parseFloat(getComputedStyle(element).lineHeight);
  if (!Number.isFinite(lineHeight) || lineHeight <= 0) return;
  const collapsedHeight = lineHeight * props.lines;
  overflowing.value = element.scrollHeight > collapsedHeight + 2;
}

async function toggle() {
  if (expanded.value) {
    manualExpanded.value = false;
    autoExpanded.value = false;
  } else {
    manualExpanded.value = true;
  }
  await nextTick();
  emit("expanded", expanded.value);
}

let stopObserving: (() => void) | null = null;
let unmounted = false;

watch(
  () => props.query,
  (query) => {
    autoExpanded.value = matchesQuery(query);
  },
  { immediate: true },
);

watch(
  () => props.text,
  async () => {
    manualExpanded.value = false;
    autoExpanded.value = matchesQuery(props.query);
    await nextTick();
    measure();
  },
);

onMounted(() => {
  if (textEl.value) stopObserving = observeResize(textEl.value, measure);
  void nextTick(measure);
  const fonts = (document as Document & { fonts?: FontFaceSet }).fonts;
  fonts?.ready.then(() => {
    if (!unmounted) measure();
  });
});

onBeforeUnmount(() => {
  unmounted = true;
  stopObserving?.();
  stopObserving = null;
});

const toggleLabel = computed(() =>
  expanded.value ? t("common.collapseText") : t("common.expandText"),
);
</script>

<template>
  <div ref="root" class="clamped-text-root">
    <component
      :is="withSlot ? 'div' : 'p'"
      :id="textId"
      ref="textEl"
      class="clamped-text-body whitespace-pre-wrap text-body"
      :class="{ 'is-expanded': expanded }"
      :style="{ '--clamp-lines': lines }"
    ><slot>{{ text }}</slot></component>
    <button
      v-if="overflowing"
      type="button"
      class="clamped-text-toggle relative mt-1 inline-flex min-h-8 items-center gap-1 rounded-lg px-1 text-meta font-medium text-accent transition-colors hover:text-fg after:absolute after:-inset-1.5 after:content-['']"
      :aria-expanded="expanded"
      :aria-controls="textId"
      @click="toggle"
    >
      <span>{{ toggleLabel }}</span>
      <AppIcon
        name="chevron-down"
        :size="14"
        class="transition-transform duration-150"
        :class="expanded ? 'rotate-180' : ''"
      />
    </button>
  </div>
</template>

<style scoped>
.clamped-text-body {
  --clamp-line-height: 1.35rem;
  margin: 0;
  line-height: var(--clamp-line-height);
  max-height: calc(var(--clamp-lines) * var(--clamp-line-height));
  overflow: hidden;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.clamped-text-body.is-expanded {
  max-height: none;
  overflow: visible;
}


@media (prefers-reduced-motion: reduce) {
  .clamped-text-toggle :deep(svg) {
    transition: none;
  }
}
</style>
