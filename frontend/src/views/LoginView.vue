<script setup lang="ts">
import { reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "../lib/api";
import { useI18n } from "../lib/i18n";
import AppButton from "../components/ui/AppButton.vue";
import BrandLockup from "../components/brand/BrandLockup.vue";
import { safeInternalPath } from "../lib/redirect";

const route = useRoute();
const router = useRouter();
const { t, locale, setLocale } = useI18n();
const error = ref("");
const busy = ref(false);
const form = reactive({ username: "", password: "" });

async function submit() {
  if (busy.value) return;
  error.value = "";
  busy.value = true;
  try {
    await api.login(form.username, form.password);
    await router.push(safeInternalPath(route.query.redirect));
  } catch (e: any) {
    error.value = e?.message || t("login.failed");
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div class="safe-frame relative isolate grid min-h-full place-items-center overflow-hidden bg-bg">
    <div class="auth-atmosphere" aria-hidden="true"></div>
    <div class="absolute right-4 top-4 z-20 flex items-center gap-1 rounded-full border border-line/60 bg-panel/85 p-1 backdrop-blur-xl" role="group" :aria-label="t('nav.language')">
      <button
        type="button"
        class="rounded-full px-2.5 py-1 text-meta transition-colors"
        :class="locale === 'zh' ? 'bg-panel2 font-medium text-fg' : 'text-muted hover:text-fg'"
        :aria-pressed="locale === 'zh'"
        @click="setLocale('zh')"
      >中文</button>
      <button
        type="button"
        class="rounded-full px-2.5 py-1 text-meta transition-colors"
        :class="locale === 'en' ? 'bg-panel2 font-medium text-fg' : 'text-muted hover:text-fg'"
        :aria-pressed="locale === 'en'"
        @click="setLocale('en')"
      >EN</button>
    </div>

    <div class="relative z-10 w-full max-w-sm">
      <div class="auth-brand mb-6">
        <BrandLockup :size="30" />
      </div>

      <form class="card auth-card space-y-5 !rounded-3xl !p-6" @submit.prevent="submit">
        <h1 class="text-[22px] font-semibold tracking-[-0.02em]">{{ t("login.welcome") }}</h1>
        <div>
          <label class="label" for="login-username">{{ t("login.username") }}</label>
          <input
            id="login-username"
            v-model="form.username"
            class="input !min-h-11"
            autocomplete="username"
            required
          />
        </div>
        <div>
          <label class="label" for="login-password">{{ t("login.password") }}</label>
          <input
            id="login-password"
            v-model="form.password"
            type="password"
            class="input !min-h-11"
            autocomplete="current-password"
            required
          />
        </div>
        <p
          v-if="error"
          class="rounded-xl bg-danger/10 px-3.5 py-2.5 text-body text-danger"
          role="alert"
        >
          {{ error }}
        </p>
        <AppButton type="submit" variant="primary" block :loading="busy" class="!min-h-11">
          {{ t("login.submit") }}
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
