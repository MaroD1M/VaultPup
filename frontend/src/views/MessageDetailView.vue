<script setup lang="ts">
import { computed } from "vue";
import { useRoute, useRouter } from "vue-router";
import MessageDetail from "../components/MessageDetail.vue";
import { useI18n } from "../lib/i18n";

const route = useRoute();
const router = useRouter();
const { t } = useI18n();

const messageId = computed(() => Number(route.params.id));
const valid = computed(
  () => Number.isInteger(messageId.value) && messageId.value > 0,
);

function goBack() {
  if (window.history.length > 1) router.back();
  else router.push("/messages");
}
</script>

<template>
  <div class="h-full">
    <MessageDetail
      v-if="valid"
      :key="messageId"
      :message-id="messageId"
      variant="page"
      @close="goBack"
      @deleted="router.push('/')"
    />
    <div v-else class="grid h-full place-items-center p-6 text-center">
      <div>
        <p class="text-body text-muted">{{ t("detail.loadFailed") }}</p>
        <button type="button" class="btn-ghost mt-3" @click="goBack">
          {{ t("detail.back") }}
        </button>
      </div>
    </div>
  </div>
</template>
