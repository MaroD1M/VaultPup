<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { api, type CollectionLink } from "../lib/api";
import { useI18n } from "../lib/i18n";
import { formatDateTime } from "../lib/datetime";
import { confirmDialog } from "../lib/confirm";
import { copyTextToClipboard } from "../lib/clipboard";
import { collectionStatus, collectionUrl } from "../lib/share";
import CollectionStatusMeta from "./CollectionStatusMeta.vue";
import AppButton from "./ui/AppButton.vue";

const props = defineProps<{
  threadId: number;
}>();

const { t } = useI18n();

const title = ref("");
const hint = ref("");
const password = ref("");
const expiresChoice = ref("604800");
const maxSubmissions = ref("200");
const maxTotalMb = ref("1024");
const allowNickname = ref(true);
const current = ref<CollectionLink | null>(null);
const loading = ref(true);
const loadFailed = ref(false);
const creating = ref(false);
const toggling = ref(false);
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

const linkUrl = computed(() =>
  current.value ? collectionUrl(current.value.token) : "",
);

const expiryText = computed(() => {
  if (!current.value) return "";
  if (!current.value.expires_at) return t("share.never");
  return t("share.expiresAt", {
    time: formatDateTime(current.value.expires_at),
  });
});

const quotaText = computed(() => {
  const link = current.value;
  if (!link) return "";
  const parts: string[] = [];
  if (link.max_submissions != null) {
    parts.push(
      t("collect.quotaSubmissions", {
        count: link.submission_count ?? 0,
        max: link.max_submissions,
      }),
    );
  } else {
    parts.push(t("collect.submissions", { count: link.submission_count ?? 0 }));
  }
  if (link.max_total_mb != null) {
    parts.push(t("collect.maxTotalSummary", { mb: link.max_total_mb }));
  }
  return parts.join(" · ");
});

const paused = computed(() => current.value?.enabled === false);
let loadSeq = 0;

function showNotice(message: string, type: "ok" | "error" = "ok") {
  notice.value = message;
  noticeType.value = type;
  window.clearTimeout(noticeTimer);
  noticeTimer = window.setTimeout(() => (notice.value = ""), 3200);
}

async function loadLinks() {
  const seq = ++loadSeq;
  loading.value = true;
  loadFailed.value = false;
  try {
    const data = await api.listCollections(props.threadId);
    if (seq !== loadSeq) return;
    const items = data.items || [];
    current.value =
      items.find((item) => collectionStatus(item) !== "expired") ?? null;
  } catch {
    if (seq !== loadSeq) return;
    current.value = null;
    loadFailed.value = true;
  } finally {
    if (seq === loadSeq) loading.value = false;
  }
}

function parseQuota(value: string): number {
  const parsed = Number(value || 0);
  return Number.isFinite(parsed) ? Math.trunc(parsed) : -1;
}

async function createCollection() {
  if (creating.value) return;
  creating.value = true;
  notice.value = "";
  try {
    const expiresIn =
      expiresChoice.value === "never" ? null : Number(expiresChoice.value);
    const link = await api.createCollection({
      thread_id: props.threadId,
      title: title.value.trim() || undefined,
      hint: hint.value.trim() || undefined,
      expires_in: expiresIn,
      password: password.value,
      max_submissions: parseQuota(maxSubmissions.value),
      max_total_mb: parseQuota(maxTotalMb.value),
      allow_nickname: allowNickname.value,
    });
    current.value = link;
    password.value = "";
  } catch (error) {
    showNotice((error as Error).message || t("collect.createFailed"), "error");
  } finally {
    creating.value = false;
  }
}

function selectField(event: Event) {
  (event.target as HTMLInputElement | null)?.select();
}

async function copyLink() {
  if (!linkUrl.value) return;
  const ok = await copyTextToClipboard(linkUrl.value);
  showNotice(ok ? t("share.copied") : t("share.copyFailed"), ok ? "ok" : "error");
}

async function toggleEnabled() {
  const link = current.value;
  if (!link || toggling.value) return;
  toggling.value = true;
  notice.value = "";
  try {
    const updated = await api.updateCollection(link.token, paused.value);
    current.value = updated;
    showNotice(updated.enabled ? t("collect.resumed") : t("collect.paused"));
  } catch (error) {
    showNotice(
      (error as Error).message ||
        (paused.value ? t("collect.resumeFailed") : t("collect.pauseFailed")),
      "error",
    );
  } finally {
    toggling.value = false;
  }
}

async function revokeCollection() {
  const link = current.value;
  if (!link || revoking.value) return;
  const ok = await confirmDialog({
    message: t("collect.revokeConfirm"),
    danger: true,
  });
  if (!ok) return;
  revoking.value = true;
  notice.value = "";
  try {
    await api.deleteCollection(link.token);
    current.value = null;
    showNotice(t("collect.revoked"));
  } catch (error) {
    showNotice((error as Error).message || t("collect.revokeFailed"), "error");
  } finally {
    revoking.value = false;
  }
}

watch(
  () => props.threadId,
  () => {
    current.value = null;
    void loadLinks();
  },
);

onMounted(() => {
  void loadLinks();
});

onBeforeUnmount(() => {
  window.clearTimeout(noticeTimer);
});
</script>

<template>
  <div class="space-y-3">
    <p v-if="loading" class="text-meta text-muted">{{ t("common.loading") }}</p>

    <div
      v-else-if="loadFailed"
      class="flex flex-wrap items-center gap-2 text-meta text-danger"
      role="alert"
    >
      <span>{{ t("library.loadFailed") }}</span>
      <AppButton size="sm" @click="loadLinks">{{ t("common.retry") }}</AppButton>
    </div>

    <form v-else-if="!current" class="space-y-3" @submit.prevent="createCollection">
      <div class="grid gap-2 sm:grid-cols-2">
        <div>
          <label class="label" :for="`collect-title-${threadId}`">
            {{ t("collect.title") }}
          </label>
          <input
            :id="`collect-title-${threadId}`"
            v-model="title"
            type="text"
            maxlength="120"
            class="input"
            :placeholder="t('collect.titlePlaceholder')"
          />
        </div>
        <div>
          <label class="label" :for="`collect-hint-${threadId}`">
            {{ t("collect.hint") }}
          </label>
          <textarea
            :id="`collect-hint-${threadId}`"
            v-model="hint"
            maxlength="500"
            rows="2"
            class="input min-h-[60px] resize-y"
            :placeholder="t('collect.hintPlaceholder')"
          ></textarea>
        </div>
      </div>

      <div class="grid gap-2 sm:grid-cols-2">
        <div>
          <label class="label" :for="`collect-expiry-${threadId}`">
            {{ t("share.expiryLabel") }}
          </label>
          <select
            :id="`collect-expiry-${threadId}`"
            v-model="expiresChoice"
            class="input"
          >
            <option v-for="option in expiryOptions" :key="option.value" :value="option.value">
              {{ option.label }}
            </option>
          </select>
        </div>
        <div>
          <label class="label" :for="`collect-password-${threadId}`">
            {{ t("share.password") }}
          </label>
          <input
            :id="`collect-password-${threadId}`"
            v-model="password"
            type="password"
            class="input"
            :placeholder="t('share.passwordPlaceholder')"
          />
        </div>
      </div>

      <div class="grid gap-2 sm:grid-cols-2">
        <div>
          <label class="label" :for="`collect-max-submissions-${threadId}`">
            {{ t("collect.maxSubmissions") }}
          </label>
          <input
            :id="`collect-max-submissions-${threadId}`"
            v-model="maxSubmissions"
            type="number"
            min="0"
            max="5000"
            class="input"
            :placeholder="t('collect.unlimitedPlaceholder')"
          />
        </div>
        <div>
          <label class="label" :for="`collect-max-total-${threadId}`">
            {{ t("collect.maxTotalMb") }}
          </label>
          <input
            :id="`collect-max-total-${threadId}`"
            v-model="maxTotalMb"
            type="number"
            min="0"
            max="102400"
            class="input"
            :placeholder="t('collect.unlimitedPlaceholder')"
          />
        </div>
      </div>

      <label class="flex cursor-pointer items-center gap-2 text-meta text-fg2">
        <input v-model="allowNickname" type="checkbox" class="h-4 w-4 accent-accent" />
        {{ t("collect.allowNickname") }}
      </label>

      <p class="text-meta leading-5 text-muted">{{ t("collect.quotaHint") }}</p>

      <AppButton
        type="submit"
        variant="primary"
        block
        :loading="creating"
        :disabled="creating"
      >
        {{ creating ? t("collect.creating") : t("collect.create") }}
      </AppButton>
    </form>

    <template v-else>
      <div class="space-y-1.5">
        <p class="text-body font-medium text-fg">
          {{ current.title || t("collect.defaultTitle") }}
        </p>
        <p v-if="current.hint" class="text-meta text-muted">{{ current.hint }}</p>
        <div class="flex flex-wrap items-center gap-2 text-meta text-muted">
          <CollectionStatusMeta :link="current" />
          <span>{{ expiryText }}</span>
        </div>
        <p v-if="quotaText" class="text-meta tabular-nums text-muted">{{ quotaText }}</p>
        <p class="text-meta text-muted">
          {{
            current.last_submitted_at
              ? t("collect.lastSubmitted", { time: formatDateTime(current.last_submitted_at) })
              : t("collect.neverSubmitted")
          }}
        </p>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <input
          :value="linkUrl"
          type="text"
          readonly
          class="input min-w-0 flex-1 font-mono text-meta"
          :aria-label="t('collect.linkLabel')"
          @focus="selectField"
        />
        <AppButton @click="copyLink">{{ t("share.copy") }}</AppButton>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <AppButton
          size="sm"
          :loading="toggling"
          :disabled="toggling"
          @click="toggleEnabled"
        >
          {{ paused ? t("collect.resume") : t("collect.pause") }}
        </AppButton>
        <AppButton
          size="sm"
          variant="danger"
          :loading="revoking"
          :disabled="revoking"
          @click="revokeCollection"
        >
          {{ t("collect.revoke") }}
        </AppButton>
      </div>
    </template>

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
