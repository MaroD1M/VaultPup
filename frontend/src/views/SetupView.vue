<script setup lang="ts">
import { reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { api } from "../lib/api";
import { useI18n, type Locale } from "../lib/i18n";
import AppButton from "../components/ui/AppButton.vue";
import BrandLockup from "../components/brand/BrandLockup.vue";

const router = useRouter();
const { t, locale, setLocale } = useI18n();
const error = ref("");
const busy = ref(false);
const form = reactive({
  token: "",
  admin_username: "",
  admin_password: "",
  bot_token: "",
  api_id: "",
  api_hash: "",
  access_mode: "personal",
  language: locale.value as Locale,
});

function onLanguageChange(value: string) {
  form.language = value as Locale;
  setLocale(form.language);
}

async function submit() {
  if (busy.value) return;
  error.value = "";
  busy.value = true;
  try {
    await api.setupVerify(form.token);
    await api.setupComplete({ ...form });
    router.push("/login");
  } catch (e: any) {
    error.value = e?.message || t("setup.failed");
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div class="safe-frame relative isolate grid min-h-full place-items-center overflow-hidden bg-bg">
    <div class="auth-atmosphere" aria-hidden="true"></div>

    <div class="relative z-10 w-full max-w-xl">
      <div class="auth-brand mb-6">
        <BrandLockup :size="30" />
      </div>

      <form class="card auth-card space-y-5 !rounded-3xl !p-6" @submit.prevent="submit">
      <div>
        <h1 class="text-[22px] font-semibold tracking-[-0.02em]">{{ t("setup.title") }}</h1>
        <p class="mt-1 text-body text-muted">{{ t("setup.tokenHint") }}</p>
      </div>

      <details class="rounded-lg border border-line bg-panel2/50 px-3 py-2 text-body">
        <summary class="cursor-pointer select-none text-fg2">{{ t("setup.prepare") }}</summary>
        <ul class="mt-2 space-y-1 text-meta text-muted">
          <li>
            Bot Token:
            <a class="text-accent underline" href="https://t.me/BotFather" target="_blank" rel="noopener noreferrer">@BotFather</a>
            — {{ t("setup.botTokenHelp") }}
          </li>
          <li>
            api_id / api_hash:
            <a class="text-accent underline" href="https://my.telegram.org/apps" target="_blank" rel="noopener noreferrer">my.telegram.org/apps</a>
            — {{ t("setup.apiHelp") }}
          </li>
          <li>{{ t("setup.tokenHelp") }} <code class="rounded bg-bg px-1">/data/SETUP_TOKEN</code></li>
        </ul>
      </details>

      <div class="grid gap-3 md:grid-cols-2">
        <div class="md:col-span-2">
          <label class="label" for="setup-token">{{ t("setup.token") }}</label>
          <input
            id="setup-token"
            v-model="form.token"
            class="input"
            placeholder="SETUP_TOKEN"
            autocomplete="off"
            required
          />
        </div>
      </div>

      <p class="section-title pt-1">{{ t("setup.accountSection") }}</p>
      <div class="grid gap-3 md:grid-cols-2">
        <div>
          <label class="label" for="setup-admin-user">{{ t("setup.adminUser") }}</label>
          <input id="setup-admin-user" v-model="form.admin_username" class="input" autocomplete="username" required />
        </div>
        <div>
          <label class="label" for="setup-admin-pass">{{ t("setup.adminPass") }}</label>
          <input id="setup-admin-pass" v-model="form.admin_password" type="password" class="input" autocomplete="new-password" required />
        </div>
      </div>

      <p class="section-title pt-1">{{ t("setup.telegramSection") }}</p>
      <div class="grid gap-3 md:grid-cols-2">
        <div class="md:col-span-2">
          <label class="label" for="setup-bot-token">
            {{ t("setup.botToken") }}
            <a class="text-accent underline" href="https://t.me/BotFather" target="_blank" rel="noopener noreferrer">BotFather</a>
          </label>
          <input id="setup-bot-token" v-model="form.bot_token" class="input" placeholder="123456:ABC..." autocomplete="off" required />
        </div>
        <div>
          <label class="label" for="setup-api-id">
            api_id
            <a class="text-accent underline" href="https://my.telegram.org/apps" target="_blank" rel="noopener noreferrer">my.telegram.org</a>
          </label>
          <input id="setup-api-id" v-model="form.api_id" class="input" inputmode="numeric" autocomplete="off" required />
        </div>
        <div>
          <label class="label" for="setup-api-hash">api_hash</label>
          <input id="setup-api-hash" v-model="form.api_hash" class="input" autocomplete="off" required />
        </div>
        <p class="text-meta text-muted md:col-span-2">{{ t("setup.apiHint") }}</p>
      </div>

      <div class="grid gap-3 md:grid-cols-2">
        <div>
          <label class="label" for="setup-language">{{ t("settings.language") }}</label>
          <select id="setup-language" :value="form.language" class="input" @change="onLanguageChange(($event.target as HTMLSelectElement).value)">
            <option value="zh">中文</option>
            <option value="en">English</option>
          </select>
        </div>
        <div>
          <label class="label" for="setup-access-mode">{{ t("setup.accessMode") }}</label>
          <select id="setup-access-mode" v-model="form.access_mode" class="input">
            <option value="personal">{{ t("mode.personal") }}</option>
            <option value="allowlist">{{ t("mode.allowlist") }}</option>
            <option value="open">{{ t("mode.open") }}</option>
          </select>
        </div>
      </div>

      <p v-if="error" class="rounded-lg bg-danger/10 px-3 py-2 text-body text-danger" role="alert">{{ error }}</p>
      <AppButton type="submit" variant="primary" block :loading="busy" class="!min-h-11">
        {{ busy ? t("setup.submitting") : t("setup.submit") }}
      </AppButton>
      </form>
    </div>
  </div>
</template>

<style scoped>
.auth-atmosphere {
  position: absolute;
  inset: 0;
  z-index: 0;
  overflow: hidden;
  pointer-events: none;
}

.auth-atmosphere::before {
  position: absolute;
  inset: -1px;
  content: "";
  background-image:
    linear-gradient(to right, rgb(var(--color-fg) / 0.055) 1px, transparent 1px),
    linear-gradient(to bottom, rgb(var(--color-fg) / 0.055) 1px, transparent 1px);
  background-size: 48px 48px;
  -webkit-mask-image: radial-gradient(ellipse 95% 82% at 50% 0%, #000 0%, transparent 72%);
  mask-image: radial-gradient(ellipse 95% 82% at 50% 0%, #000 0%, transparent 72%);
}

.auth-atmosphere::after {
  position: absolute;
  inset: 0;
  content: "";
  background:
    radial-gradient(44rem 30rem at 8% -10%, rgb(var(--color-accent) / 0.18), transparent 62%),
    radial-gradient(36rem 26rem at 92% 6%, rgb(var(--color-focus) / 0.12), transparent 64%),
    radial-gradient(48rem 32rem at 50% 118%, rgb(var(--color-accent) / 0.1), transparent 66%);
}

.auth-brand {
  animation: auth-brand-in 640ms cubic-bezier(0.22, 1, 0.36, 1) both;
  transform-origin: left center;
}

.auth-brand :deep(.brand-lockup__mark) {
  animation: auth-mark-in 700ms cubic-bezier(0.22, 1, 0.36, 1) both;
}

.auth-card {
  border-color: rgb(var(--color-line) / 0.85);
  background: rgb(var(--color-panel) / 0.8);
  box-shadow:
    0 1px 0 rgb(255 255 255 / 0.06) inset,
    0 2px 8px rgb(0 0 0 / 0.08),
    0 18px 48px -30px rgb(0 0 0 / 0.55);
  -webkit-backdrop-filter: blur(18px) saturate(1.15);
  backdrop-filter: blur(18px) saturate(1.15);
  animation: auth-card-in 720ms cubic-bezier(0.22, 1, 0.36, 1) 90ms both;
}

.auth-card:focus-within {
  border-color: rgb(var(--color-accent) / 0.4);
}

.auth-card :deep(.input:focus) {
  border-color: rgb(var(--color-accent));
  box-shadow: 0 0 0 3px rgb(var(--color-focus) / 0.22);
}

.auth-card :deep(a:focus-visible) {
  border-radius: 4px;
  outline: 2px solid rgb(var(--color-focus));
  outline-offset: 2px;
}

html[data-theme="light"] .auth-card {
  background: rgb(var(--color-panel) / 0.78);
  box-shadow:
    0 1px 0 rgb(255 255 255 / 0.85) inset,
    0 2px 8px rgb(var(--color-fg) / 0.08),
    0 20px 50px -34px rgb(var(--color-fg) / 0.35);
}

@supports not ((-webkit-backdrop-filter: blur(1px)) or (backdrop-filter: blur(1px))) {
  .auth-card {
    background: rgb(var(--color-panel));
  }
}

@keyframes auth-brand-in {
  from {
    opacity: 0;
    transform: translateY(8px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@keyframes auth-mark-in {
  from {
    opacity: 0;
    transform: scale(0.72);
  }
  to {
    opacity: 1;
    transform: scale(1);
  }
}

@keyframes auth-card-in {
  from {
    opacity: 0;
    transform: translateY(12px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@media (prefers-reduced-motion: reduce) {
  .auth-brand,
  .auth-brand :deep(.brand-lockup__mark),
  .auth-card {
    animation: none;
  }
}
</style>
