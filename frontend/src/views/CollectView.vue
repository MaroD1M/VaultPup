<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { api, type PublicCollection } from "../lib/api";
import { useI18n } from "../lib/i18n";
import { formatDateTime } from "../lib/datetime";
import AppButton from "../components/ui/AppButton.vue";
import EmptyState from "../components/ui/EmptyState.vue";
import ListSkeleton from "../components/ui/ListSkeleton.vue";
import PublicShell from "../components/PublicShell.vue";

const route = useRoute();
const { t } = useI18n();

const loading = ref(true);
const failed = ref(false);
const failedText = ref("");
const locked = ref(false);
const password = ref("");
const unlockError = ref("");
const meta = ref<PublicCollection | null>(null);
const text = ref("");
const nickname = ref("");
const files = ref<File[]>([]);
const fileInput = ref<HTMLInputElement | null>(null);
const filesError = ref("");
const submitting = ref(false);
const submitError = ref("");
const submitted = ref(false);

const token = computed(() => String(route.params.token || ""));

const expiryText = computed(() => {
  if (!meta.value) return "";
  if (!meta.value.expires_at) return t("share.never");
  return t("share.expiresAt", {
    time: formatDateTime(meta.value.expires_at),
  });
});

const totalLimitBytes = computed<number | null>(() => {
  const value = meta.value;
  if (!value) return null;
  let limit = value.max_total_mb > 0 ? value.max_total_mb * 1024 * 1024 : null;
  if (value.remaining_bytes != null) {
    limit = limit == null ? value.remaining_bytes : Math.min(limit, value.remaining_bytes);
  }
  return limit;
});

const limitsText = computed(() => {
  const value = meta.value;
  if (!value) return "";
  const parts: string[] = [];
  if (value.max_files > 0) {
    parts.push(t("collect.limitFiles", { count: value.max_files }));
  }
  if (value.max_file_mb > 0) {
    parts.push(t("collect.limitFileSize", { mb: value.max_file_mb }));
  }
  if (value.max_total_mb > 0) {
    parts.push(t("collect.limitTotalSize", { mb: value.max_total_mb }));
  }
  return parts.length ? parts.join(" · ") : t("collect.unlimited");
});

function formatSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value >= 10 ? value.toFixed(0) : value.toFixed(1)} ${units[unit]}`;
}

function resetForm() {
  text.value = "";
  nickname.value = "";
  files.value = [];
  filesError.value = "";
  submitError.value = "";
  submitted.value = false;
}

async function load(reset = true) {
  loading.value = true;
  failed.value = false;
  failedText.value = "";
  locked.value = false;
  unlockError.value = "";
  if (reset) resetForm();
  try {
    meta.value = await api.publicCollection(token.value, password.value);
  } catch (error: any) {
    meta.value = null;
    if (error?.status === 401) {
      locked.value = true;
      if (password.value) unlockError.value = t("share.unlockFailed");
    } else if (error?.status === 429) {
      failed.value = true;
      failedText.value = t("collect.rateLimited");
    } else if (error?.status === 410) {
      failed.value = true;
      failedText.value = t("collect.fullHint");
    } else {
      failed.value = true;
      failedText.value = t("collect.unavailableHint");
    }
  } finally {
    loading.value = false;
  }
}

function addFiles(picked: File[]) {
  if (!picked.length || !meta.value) return;
  filesError.value = "";
  const maxFiles = meta.value.max_files;
  const maxFileBytes = meta.value.max_file_mb * 1024 * 1024;
  const next = [...files.value];
  for (const file of picked) {
    if (maxFiles > 0 && next.length >= maxFiles) {
      filesError.value = t("collect.tooManyFiles", { count: maxFiles });
      break;
    }
    if (maxFileBytes > 0 && file.size > maxFileBytes) {
      filesError.value = t("collect.fileTooLarge", {
        name: file.name,
        mb: meta.value.max_file_mb,
      });
      continue;
    }
    next.push(file);
  }
  files.value = next;
}

function onFilesPicked(event: Event) {
  const input = event.target as HTMLInputElement | null;
  const picked = Array.from(input?.files || []);
  if (input) input.value = "";
  addFiles(picked);
}

function onPaste(event: ClipboardEvent) {
  const data = event.clipboardData;
  if (!data) return;
  let picked = Array.from(data.files || []);
  if (!picked.length) {
    picked = Array.from(data.items || [])
      .filter((item) => item.kind === "file")
      .map((item) => item.getAsFile())
      .filter((file): file is File => file !== null);
  }
  if (!picked.length) return;
  event.preventDefault();
  addFiles(picked);
}

function removeFile(index: number) {
  files.value.splice(index, 1);
  filesError.value = "";
}

async function submit() {
  const value = meta.value;
  if (!value || submitting.value) return;
  submitError.value = "";
  const body = text.value.trim();
  if (!body && !files.value.length) {
    submitError.value = t("collect.emptySubmit");
    return;
  }
  const limitBytes = totalLimitBytes.value;
  if (limitBytes != null) {
    const total = files.value.reduce((sum, file) => sum + file.size, 0);
    if (total > limitBytes) {
      submitError.value = t("collect.totalTooLarge", { size: formatSize(limitBytes) });
      return;
    }
  }
  submitting.value = true;
  try {
    const form = new FormData();
    form.append("text", body);
    if (value.allow_nickname && nickname.value.trim()) {
      form.append("nickname", nickname.value.trim());
    }
    for (const file of files.value) {
      form.append("files", file, file.name);
    }
    await api.submitPublicCollection(token.value, form, password.value);
    resetForm();
    submitted.value = true;
  } catch (error: any) {
    if (error?.status === 401) {
      locked.value = true;
      unlockError.value = t("share.unlockFailed");
    } else if (error?.status === 404) {
      failed.value = true;
      failedText.value = t("collect.unavailableHint");
    } else if (error?.status === 410) {
      failed.value = true;
      failedText.value = t("collect.fullHint");
    } else if (error?.status === 429) {
      submitError.value = t("collect.rateLimited");
    } else {
      submitError.value = (error as Error).message || t("collect.submitFailed");
    }
  } finally {
    submitting.value = false;
  }
}

async function submitAnother() {
  submitted.value = false;
  await load(false);
}

watch(
  token,
  () => {
    password.value = "";
    void load();
  },
  { immediate: true },
);
</script>

<template>
  <PublicShell :label="t('collect.linkType')">
      <div v-if="loading" class="mx-auto max-w-2xl">
        <ListSkeleton variant="rows" :count="3" :label="t('common.loading')" />
      </div>

      <EmptyState
        v-else-if="locked"
        class="public-state"
        icon="lock"
        :title="t('collect.passwordTitle')"
        :hint="t('collect.passwordHint')"
      >
        <form class="flex flex-wrap items-center justify-center gap-2" @submit.prevent="load()">
          <input
            v-model="password"
            type="password"
            class="input max-w-[16rem]"
            :placeholder="t('share.passwordInputPlaceholder')"
            :aria-label="t('share.password')"
            autocomplete="current-password"
          />
          <AppButton type="submit" variant="primary" :loading="loading">
            {{ t("share.unlock") }}
          </AppButton>
        </form>
        <p v-if="unlockError" class="mt-2 text-meta text-danger" role="alert">
          {{ unlockError }}
        </p>
      </EmptyState>

      <EmptyState
        v-else-if="failed || !meta"
        class="public-state"
        icon="alert"
        :title="t('collect.unavailableTitle')"
        :hint="failedText || t('collect.unavailableHint')"
      >
        <AppButton variant="primary" :loading="loading" @click="load()">
          {{ t("common.retry") }}
        </AppButton>
      </EmptyState>

      <EmptyState
        v-else-if="submitted"
        class="public-state"
        icon="inbox"
        :title="t('collect.submitted')"
        :hint="t('collect.submittedHint')"
      >
        <AppButton variant="primary" @click="submitAnother">
          {{ t("collect.submitAnother") }}
        </AppButton>
      </EmptyState>

      <template v-else>
        <div class="mb-4 flex flex-wrap items-center gap-2 text-meta text-muted">
          <span class="chip px-2 py-0 text-caption text-fg2">{{ t("collect.linkType") }}</span>
          <span>{{ expiryText }}</span>
          <span>· {{ limitsText }}</span>
          <span v-if="meta.remaining_submissions != null">
            · {{ t("collect.remainingSubmissions", { count: meta.remaining_submissions }) }}
          </span>
          <span v-if="meta.remaining_bytes != null">
            · {{ t("collect.remainingCapacity", { size: formatSize(meta.remaining_bytes) }) }}
          </span>
        </div>

        <section class="public-panel rounded-2xl border border-line/60 px-4 py-4 sm:px-5 sm:py-5">
          <h1 class="text-title font-semibold text-fg">
            {{ meta.title || t("collect.defaultTitle") }}
          </h1>
          <p v-if="meta.hint" class="mt-2 whitespace-pre-wrap break-words text-body text-fg2">
            {{ meta.hint }}
          </p>

          <form class="mt-4 space-y-4" @submit.prevent="submit" @paste="onPaste">
            <div>
              <label for="collect-text" class="label">{{ t("collect.textLabel") }}</label>
              <textarea
                id="collect-text"
                v-model="text"
                class="input min-h-[6rem] resize-y sm:min-h-[8rem]"
                maxlength="10000"
                :placeholder="t('collect.textPlaceholder')"
              ></textarea>
            </div>

            <div v-if="meta.allow_nickname">
              <label for="collect-nickname" class="label">{{ t("collect.nickname") }}</label>
              <input
                id="collect-nickname"
                v-model="nickname"
                type="text"
                maxlength="64"
                class="input"
                :placeholder="t('collect.nicknamePlaceholder')"
                autocomplete="name"
              />
            </div>

            <div>
              <span class="label">{{ t("collect.files") }}</span>
              <input
                ref="fileInput"
                type="file"
                multiple
                class="sr-only"
                :aria-label="t('collect.addFiles')"
                @change="onFilesPicked"
              />
              <AppButton type="button" size="sm" @click="fileInput?.click()">
                {{ t("collect.addFiles") }}
              </AppButton>
              <p class="mt-1.5 text-meta text-muted">{{ t("collect.pasteHint") }}</p>
              <p v-if="filesError" class="mt-1.5 text-meta text-danger" role="alert">
                {{ filesError }}
              </p>
              <ul v-if="files.length" class="mt-2 space-y-1.5">
                <li
                  v-for="(file, index) in files"
                  :key="`${file.name}-${file.size}-${index}`"
                  class="flex items-center gap-2 rounded-lg border border-line/60 bg-panel2/50 px-2.5 py-1.5 text-meta"
                >
                  <span class="min-w-0 flex-1 truncate">{{ file.name }}</span>
                  <span class="shrink-0 tabular-nums text-muted">{{ formatSize(file.size) }}</span>
                  <button
                    type="button"
                    class="inline-grid h-7 w-7 shrink-0 place-items-center rounded-full text-muted transition-colors hover:bg-panel2 hover:text-danger"
                    :aria-label="t('collect.removeFile')"
                    :title="t('collect.removeFile')"
                    @click="removeFile(index)"
                  >
                    ✕
                  </button>
                </li>
              </ul>
            </div>

            <p v-if="submitError" class="rounded-lg bg-danger/10 px-3 py-2 text-meta text-danger" role="alert">
              {{ submitError }}
            </p>

            <div class="flex justify-end">
              <AppButton
                type="submit"
                variant="primary"
                :loading="submitting"
                :disabled="submitting"
              >
                {{ submitting ? t("collect.submitting") : t("collect.submit") }}
              </AppButton>
            </div>
          </form>
        </section>
      </template>
  </PublicShell>
</template>
