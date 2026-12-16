<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { api, type ShareLink, type ShareScope } from "../lib/api";
import { useI18n } from "../lib/i18n";
import { formatDateTime } from "../lib/datetime";
import { confirmDialog } from "../lib/confirm";

const props = defineProps<{
  scopeType: ShareScope;
  scopeId: number;
}>();

const { t } = useI18n();

const expiresChoice = ref("604800");
const password = ref("");
const activeShare = ref<ShareLink | null>(null);
const creating = ref(false);
const revoking = ref(false);
const notice = ref("");
const noticeType = ref<"ok" | "error">("ok");
let noticeTimer: number | undefined;

const expiryOptions = computed(() => [
  { value: "86400", label: t("share.expiry1d") },
  { value: "604800", label: t("share.expiry7d") },
  { value: "2592000", label: t("share.expiry30d") },
  { value: "never", label: t("share.expiryNever") },
]);

const shareUrl = computed(() =>
  activeShare.value
    ? `${window.location.origin}/s/${activeShare.value.token}`
    : "",
);

const expiryText = computed(() => {
  if (!activeShare.value) return "";
  if (!activeShare.value.expires_at) return t("share.never");
  return t("share.expiresAt", {
    time: formatDateTime(activeShare.value.expires_at),
  });
});

function showNotice(message: string, type: "ok" | "error" = "ok") {
  notice.value = message;
  noticeType.value = type;
  window.clearTimeout(noticeTimer);
  noticeTimer = window.setTimeout(() => (notice.value = ""), 3200);
}

function isActive(link: ShareLink): boolean {
  if (!link.expires_at) return true;
  const expires = new Date(link.expires_at).getTime();
  return Number.isFinite(expires) ? expires > Date.now() : false;
}

async function loadActiveShare() {
  try {
    const data = await api.listShares();
    const match = (data.items || []).find(
      (item) =>
        item.scope_type === props.scopeType &&
        item.scope_id === props.scopeId &&
        isActive(item),
    );
    activeShare.value = match ?? null;
  } catch {
    activeShare.value = null;
  }
}

async function createShare() {
  if (creating.value) return;
  creating.value = true;
  notice.value = "";
  try {
    const expiresIn =
      expiresChoice.value === "never" ? null : Number(expiresChoice.value);
    const link = await api.createShare(
      props.scopeType,
      props.scopeId,
      expiresIn,
      password.value,
    );
    activeShare.value = link;
    password.value = "";
  } catch (error) {
    showNotice((error as Error).message || t("share.createFailed"), "error");
  } finally {
    creating.value = false;
  }
}

function selectShareField(event: Event) {
  (event.target as HTMLInputElement | null)?.select();
}

async function copyLink() {
  if (!shareUrl.value) return;
  try {
    await navigator.clipboard.writeText(shareUrl.value);
    showNotice(t("share.copied"));
  } catch {
    const field = document.createElement("textarea");
    field.value = shareUrl.value;
    field.style.position = "fixed";
    field.style.opacity = "0";
    document.body.appendChild(field);
    field.select();
    try {
      document.execCommand("copy");
      showNotice(t("share.copied"));
    } catch {
      showNotice(t("share.copyFailed"), "error");
    } finally {
      document.body.removeChild(field);
    }
  }
}

async function revokeShare() {
  if (!activeShare.value || revoking.value) return;
  const ok = await confirmDialog({
    message: t("library.shareRevokeConfirm"),
    danger: true,
  });
  if (!ok) return;
  revoking.value = true;
  notice.value = "";
  try {
    await api.revokeShare(activeShare.value.token);
    activeShare.value = null;
    showNotice(t("share.revoked"));
  } catch (error) {
    showNotice((error as Error).message || t("share.revokeFailed"), "error");
  } finally {
    revoking.value = false;
  }
}

watch(
  () => [props.scopeType, props.scopeId],
  () => {
    activeShare.value = null;
    void loadActiveShare();
  },
);

onMounted(() => {
  void loadActiveShare();
});

onBeforeUnmount(() => {
  window.clearTimeout(noticeTimer);
});
</script>

<template>
  <div class="space-y-2">
    <div v-if="!activeShare" class="flex flex-wrap items-end gap-2">
      <div>
        <label class="label" :for="`share-expiry-${scopeType}-${scopeId}`">
          {{ t("share.expiryLabel") }}
        </label>
        <select
          :id="`share-expiry-${scopeType}-${scopeId}`"
          v-model="expiresChoice"
          class="input max-w-[10rem]"
        >
          <option v-for="option in expiryOptions" :key="option.value" :value="option.value">
            {{ option.label }}
          </option>
        </select>
      </div>
      <div>
        <label class="label" :for="`share-password-${scopeType}-${scopeId}`">
          {{ t("share.password") }}
        </label>
        <input
          :id="`share-password-${scopeType}-${scopeId}`"
          v-model="password"
          type="password"
          class="input max-w-[12rem]"
          :placeholder="t('share.passwordPlaceholder')"
        />
      </div>
      <button
        type="button"
        class="btn-primary"
        :disabled="creating"
        @click="createShare"
      >
        {{ creating ? t("share.creating") : t("share.create") }}
      </button>
    </div>

    <div v-else class="space-y-2">
      <div class="flex flex-wrap items-center gap-2 text-meta text-muted">
        <span>{{ expiryText }}</span>
        <span v-if="activeShare.password_protected" class="rounded-full bg-panel2 px-2 py-0.5">
          {{ t("share.protected") }}
        </span>
        <span>{{ t("share.views", { count: activeShare.view_count ?? 0 }) }}</span>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <input
          :value="shareUrl"
          type="text"
          readonly
          class="input min-w-0 flex-1 font-mono text-meta"
          :aria-label="t('share.title')"
          @focus="selectShareField"
        />
        <button type="button" class="btn-ghost" @click="copyLink">
          {{ t("share.copy") }}
        </button>
        <button
          type="button"
          class="btn-danger"
          :disabled="revoking"
          @click="revokeShare"
        >
          {{ t("share.revoke") }}
        </button>
      </div>
    </div>

    <p
      v-if="notice"
      class="rounded-lg px-3 py-2 text-meta"
      :class="noticeType === 'error' ? 'bg-danger/10 text-danger' : 'bg-success/10 text-success'"
      aria-live="polite"
    >
      {{ notice }}
    </p>
  </div>
</template>
