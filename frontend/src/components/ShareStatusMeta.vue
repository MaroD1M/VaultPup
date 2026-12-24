<script setup lang="ts">
import { computed } from "vue";
import type { ShareLink } from "../lib/api";
import { useI18n } from "../lib/i18n";
import { shareStatus } from "../lib/share";

const props = withDefaults(
  defineProps<{
    link: Pick<ShareLink, "status" | "expires_at" | "password_protected" | "view_count">;
    showStatus?: boolean;
    showPassword?: boolean;
    showViews?: boolean;
  }>(),
  { showStatus: true, showPassword: true, showViews: true },
);

const { t } = useI18n();
const status = computed(() => shareStatus(props.link));
</script>

<template>
  <span
    v-if="showStatus"
    class="chip min-h-0 px-2 py-0.5 text-caption"
    :class="status === 'expired' ? 'text-danger' : 'text-success'"
  >
    {{ t(status === "expired" ? "share.statusExpired" : "share.statusActive") }}
  </span>
  <span
    v-if="showPassword && link.password_protected"
    class="chip min-h-0 px-2 py-0.5 text-caption text-warning"
  >
    {{ t("share.protected") }}
  </span>
  <span v-if="showViews" class="tabular-nums">
    {{ t("share.views", { count: link.view_count ?? 0 }) }}
  </span>
</template>
