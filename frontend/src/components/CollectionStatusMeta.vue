<script setup lang="ts">
import { computed } from "vue";
import type { CollectionLink } from "../lib/api";
import { useI18n } from "../lib/i18n";
import { collectionStatus } from "../lib/share";

const props = withDefaults(
  defineProps<{
    link: Pick<
      CollectionLink,
      | "status"
      | "enabled"
      | "expires_at"
      | "password_protected"
      | "submission_count"
      | "max_submissions"
      | "submitted_bytes"
      | "max_total_mb"
    >;
    showStatus?: boolean;
    showPassword?: boolean;
    showSubmissions?: boolean;
  }>(),
  { showStatus: true, showPassword: true, showSubmissions: true },
);

const { t } = useI18n();
const status = computed(() => collectionStatus(props.link));
const statusLabel = computed(() => {
  if (status.value === "expired") return t("share.statusExpired");
  if (status.value === "paused") return t("collect.statusPaused");
  if (status.value === "full") return t("collect.statusFull");
  return t("share.statusActive");
});
const statusClass = computed(() => {
  if (status.value === "active") return "text-success";
  if (status.value === "paused") return "text-warning";
  return "text-danger";
});
</script>

<template>
  <span
    v-if="showStatus"
    class="chip min-h-0 px-2 py-0.5 text-caption"
    :class="statusClass"
  >
    {{ statusLabel }}
  </span>
  <span
    v-if="showPassword && link.password_protected"
    class="chip min-h-0 px-2 py-0.5 text-caption text-warning"
  >
    {{ t("share.protected") }}
  </span>
  <span v-if="showSubmissions" class="tabular-nums">
    {{ t("collect.submissions", { count: link.submission_count ?? 0 }) }}
  </span>
</template>
