<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "../lib/api";
import { confirmDialog } from "../lib/confirm";
import { useI18n } from "../lib/i18n";
import { showToast } from "../lib/toast";
import { formatDate, formatDateTime, formatTime } from "../lib/datetime";
import PageHeader from "../components/ui/PageHeader.vue";
import AppButton from "../components/ui/AppButton.vue";
import IconButton from "../components/ui/IconButton.vue";
import ListSkeleton from "../components/ui/ListSkeleton.vue";
import ErrorState from "../components/ui/ErrorState.vue";
import InfoTip from "../components/ui/InfoTip.vue";
import AppIcon from "../components/ui/AppIcon.vue";
import Avatar from "../components/Avatar.vue";
import EmptyState from "../components/ui/EmptyState.vue";
import SecurityPanel from "../components/security/SecurityPanel.vue";

const { t } = useI18n();
const route = useRoute();
const router = useRouter();
type AccessTab = "policy" | "pending" | "security" | "audit";
const accessTabs = computed<{ key: AccessTab; label: string }[]>(() => [
  { key: "policy", label: t("access.tabPolicy") },
  { key: "pending", label: t("access.tabPending") },
  { key: "security", label: t("nav.security") },
  { key: "audit", label: t("access.tabAudit") },
]);
function normalizeTab(value: unknown): AccessTab {
  const raw = Array.isArray(value) ? value[0] : value;
  const tabValue = String(raw);
  if (tabValue === "modes" || tabValue === "rules") return "policy";
  return ["policy", "pending", "security", "audit"].includes(tabValue)
    ? (tabValue as AccessTab)
    : "policy";
}
const activeTab = ref<AccessTab>(normalizeTab(route.query.tab));
watch(
  () => route.query.tab,
  (value) => {
    activeTab.value = normalizeTab(value);
  },
);
function setTab(tab: AccessTab) {
  activeTab.value = tab;
  void router.replace({ query: { ...route.query, tab } });
}
const accessTabButtons = ref<HTMLButtonElement[]>([]);
function setAccessTabButton(el: any, index: number) {
  if (el instanceof HTMLButtonElement) accessTabButtons.value[index] = el;
}
function onAccessTabKeydown(event: KeyboardEvent, index: number) {
  const last = accessTabs.value.length - 1;
  let next: number | null = null;
  if (event.key === "ArrowRight") next = index === last ? 0 : index + 1;
  else if (event.key === "ArrowLeft") next = index === 0 ? last : index - 1;
  else if (event.key === "Home") next = 0;
  else if (event.key === "End") next = last;
  if (next == null) return;
  event.preventDefault();
  setTab(accessTabs.value[next].key);
  void Promise.resolve().then(() => accessTabButtons.value[next as number]?.focus());
}
const mode = ref("personal");
const pending = ref<any[]>([]);
const rules = ref<any[]>([]);
const audit = ref<any[]>([]);
const auditLoading = ref(false);
const auditFailed = ref(false);
const auditOffset = ref(0);
const auditTotal = ref(0);
const auditNext = ref<number | null>(null);
const auditLimit = ref(20);
const auditPageSizes = [20, 50, 100];
const auditFilter = reactive({
  q: "",
  action: "all",
  actor: "",
  category: "all",
  since: "",
  until: "",
});
const auditCategories = ["all", "access", "settings", "message", "storage", "security", "backup"];
const auditActions = [
  "access.approve", "access.deny", "access.rule.allow", "access.rule.deny",
  "access.rule.delete", "access.mode",
  "settings.update", "settings.secrets.update", "settings.proxy.set",
  "settings.proxy.clear", "settings.import",
  "message.trash", "message.restore", "message.purge",
  "message.bulk.favorite", "message.bulk.tag", "message.bulk.folder",
  "message.bulk.delete", "message.bulk.export", "ingest.rate_limited",
  "reminder.bulk.delete", "share.bulk.revoke", "backup.delete",
];
let auditSeq = 0;
const loading = ref(true);
const failed = ref(false);
const form = reactive({ kind: "user", tg_id: "", action: "allow" });
const adminId = ref("");
const ratePerMin = ref<number | string>(30);
const notifyOnIngest = ref(false);
const ruleFilter = reactive({ q: "", action: "all", scope: "all" });
const selectedRules = ref<number[]>([]);
const filteredRules = computed(() => {
  const q = ruleFilter.q.trim().toLowerCase();
  return rules.value.filter((r) => {
    if (ruleFilter.action !== "all" && r.action !== ruleFilter.action) return false;
    if (ruleFilter.scope !== "all" && r.scope !== ruleFilter.scope) return false;
    if (!q) return true;
    return [
      r.kind, r.tg_id, r.username, r.title, r.display_name, r.action, r.scope,
    ]
      .filter((v) => v != null)
      .some((v) => String(v).toLowerCase().includes(q));
  });
});

const auditActionLabels: Record<string, string> = {
  "access.approve": "access.auditActionApprove",
  "access.deny": "access.auditActionDeny",
  "access.rule.allow": "access.auditActionRuleAllow",
  "access.rule.deny": "access.auditActionRuleDeny",
  "access.rule.delete": "access.auditActionRuleDelete",
  "access.mode": "access.auditActionMode",
  "settings.update": "access.auditActionSettingsUpdate",
  "settings.secrets.update": "access.auditActionSettingsSecretsUpdate",
  "settings.proxy.set": "access.auditActionSettingsProxySet",
  "settings.proxy.clear": "access.auditActionSettingsProxyClear",
  "settings.import": "access.auditActionSettingsImport",
  "message.trash": "access.auditActionMessageTrash",
  "message.restore": "access.auditActionMessageRestore",
  "message.purge": "access.auditActionMessagePurge",
  "message.bulk.favorite": "access.auditActionBulkFavorite",
  "message.bulk.tag": "access.auditActionBulkTag",
  "message.bulk.folder": "access.auditActionBulkFolder",
  "message.bulk.delete": "access.auditActionBulkDelete",
  "message.bulk.export": "access.auditActionBulkExport",
  "ingest.rate_limited": "access.auditActionIngestRateLimited",
  "reminder.bulk.delete": "access.auditActionBulkReminderDelete",
  "share.bulk.revoke": "access.auditActionBulkShareRevoke",
  "backup.delete": "access.auditActionBackupDelete",
  "storage.gc": "access.auditActionStorageGc",
  "trash.manual_purge": "access.auditActionTrashManualPurge",
  "trash.auto_purge": "access.auditActionTrashAutoPurge",
};

const auditFieldLabels: Record<string, string> = {
  applied: "access.auditFieldApplied",
  skipped: "access.auditFieldSkipped",
  keys: "access.auditFieldKeys",
  messages: "access.auditFieldMessages",
  files: "access.auditFieldFiles",
  shares: "access.auditFieldShares",
  failed: "access.auditFieldFailed",
  mode: "access.auditFieldMode",
  endpoint: "access.auditFieldEndpoint",
};

const modes = ["personal", "allowlist", "open"] as const;
const allowRulesActive = computed(() => mode.value === "allowlist");
const pendingActive = computed(() => mode.value === "allowlist");

function modeKey(value: string): string {
  return value.charAt(0).toUpperCase() + value.slice(1);
}

function modeLabel(value: string): string {
  if (value === "personal") return t("access.modePersonal");
  if (value === "allowlist") return t("access.modeAllowlist");
  return t("access.modeOpen");
}

function modeDesc(value: string): string {
  return t(`access.mode${modeKey(value)}Desc`);
}

const modeNote = computed(() => t(`access.mode${modeKey(mode.value)}Note`));

function kindLabel(value: string): string {
  if (value === "user") return t("access.kindUser");
  if (value === "chat") return t("access.kindChat");
  if (value === "channel") return t("access.kindChannel");
  if (value === "group") return t("access.kindGroup");
  return value;
}

function actionLabel(value: string): string {
  return value === "allow" ? t("access.allow") : t("access.deny");
}

function scopeLabel(value: string): string {
  return value === "ingest" ? t("access.scopeIngest") : t("access.scopeSync");
}

function auditActionLabel(value: string): string {
  const key = auditActionLabels[value];
  return key ? t(key) : value;
}

function usernameText(value: string | null | undefined): string {
  if (!value) return "";
  return value.startsWith("@") ? value : `@${value}`;
}

function auditFieldLabel(key: string): string {
  const label = auditFieldLabels[key];
  return label ? t(label) : key;
}

function auditCategoryLabel(value: string): string {
  if (value === "all") return t("access.all");
  return t(`access.auditCategory${value.charAt(0).toUpperCase()}${value.slice(1)}`);
}

function auditIcon(action: string): string {
  if (action.startsWith("settings.")) return "settings";
  if (action.startsWith("message.")) return "messages";
  if (action.startsWith("storage.") || action.startsWith("trash.")) return "trash";
  if (action.startsWith("security.")) return "security";
  if (action.startsWith("backup.")) return "jobs";
  return "access";
}

function auditTone(action: string): string {
  if (action.includes("delete") || action.includes("deny") || action.endsWith(".failed")) {
    return "text-danger";
  }
  if (action.includes("approve") || action.includes("allow") || action.includes("restore")) {
    return "text-success";
  }
  if (action.startsWith("security.")) return "text-warning";
  return "text-accent";
}

function auditTargetHref(value: string | null): string | null {
  if (!value) return null;
  const [kind, id] = value.split(":", 2);
  if (kind === "message" && id && /^\d+$/.test(id)) return `/message/${id}`;
  return null;
}

function auditEntries(detail: string | null | undefined, action = "") {
  if (!detail) return [];
  if (action === "access.mode") {
    return [{ label: auditFieldLabel("mode"), value: modeLabel(detail.trim()) }];
  }
  const parsed = parseAuditDetail(detail);
  if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
    return Object.entries(parsed as Record<string, unknown>).map(([key, value]) => ({
      label: auditFieldLabel(key),
      value: formatAuditValue(value),
    }));
  }
  const trimmed = detail.trim();
  if (trimmed.includes("=") && !trimmed.includes("://")) {
    return trimmed.split(/\s+/).map((part) => {
      const index = part.indexOf("=");
      if (index <= 0) return { label: "", value: part };
      return {
        label: auditFieldLabel(part.slice(0, index)),
        value: part.slice(index + 1),
      };
    });
  }
  return [{ label: "", value: detail }];
}

const auditGroups = computed(() => {
  const groups = new Map<string, typeof audit.value>();
  for (const row of audit.value) {
    const key = formatDate(row.created_at) || t("common.unknown");
    const list = groups.get(key) ?? [];
    list.push(row);
    groups.set(key, list);
  }
  return [...groups.entries()];
});

function auditTargetLabel(value: string): string {
  const [kind, id] = value.split(":", 2);
  if (["user", "chat", "channel", "group"].includes(kind) && id) {
    return `${kindLabel(kind)} #${id}`;
  }
  if (kind === "message" && id) return `${t("access.auditTargetMessage")} #${id}`;
  if (kind === "settings") return t("access.auditTargetSettings");
  if (kind === "secrets") return t("access.auditTargetSecrets");
  if (kind === "proxy") return t("access.auditTargetProxy");
  if (kind === "storage") return t("access.auditTargetStorage");
  if (kind === "trash") return t("access.auditTargetTrash");
  return value;
}

function formatAuditValue(value: unknown): string {
  if (Array.isArray(value)) return value.map((item) => String(item)).join(", ");
  if (value === null || value === undefined) return "";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function parseAuditDetail(detail: string): unknown {
  const trimmed = detail.trim();
  if (!trimmed.startsWith("{") && !trimmed.startsWith("[")) return null;
  try {
    return JSON.parse(trimmed);
  } catch {
    return null;
  }
}

function auditSummary(detail: string | null | undefined, action = ""): string {
  if (!detail) return "";
  if (action === "access.mode") {
    const raw = detail.trim();
    const value = ["personal", "allowlist", "open"].includes(raw) ? modeLabel(raw) : raw;
    return `${auditFieldLabel("mode")}: ${value}`;
  }
  const parsed = parseAuditDetail(detail);
  if (Array.isArray(parsed)) return formatAuditValue(parsed);
  if (parsed && typeof parsed === "object") {
    return Object.entries(parsed as Record<string, unknown>)
      .map(([key, value]) => {
        const text = formatAuditValue(value);
        return text ? `${auditFieldLabel(key)}: ${text}` : "";
      })
      .filter(Boolean)
      .join(" · ");
  }
  const trimmed = detail.trim();
  if (trimmed.includes("=") && !trimmed.includes("://")) {
    return trimmed
      .split(/\s+/)
      .map((part) => {
        const index = part.indexOf("=");
        if (index <= 0) return part;
        return `${auditFieldLabel(part.slice(0, index))}=${part.slice(index + 1)}`;
      })
      .join(" ");
  }
  return detail;
}

function normalizeAdminIds(value: string): string {
  const seen = new Set<string>();
  for (const part of value.split(/[\s,;]+/)) {
    if (!/^\d+$/.test(part)) continue;
    const number = Number(part);
    if (!Number.isSafeInteger(number) || number <= 0) continue;
    seen.add(String(number));
  }
  return Array.from(seen).join(",");
}

function asBool(value: unknown): boolean {
  return value === true || value === 1 || value === "1" || value === "true";
}

async function load() {
  loading.value = true;
  failed.value = false;
  try {
    selectedRules.value = [];
    mode.value = (await api.getMode()).mode;
    pending.value = (await api.getPending()).items;
    rules.value = (await api.getRules()).items;
    await loadAudit(auditOffset.value);
    const settings = await api.getSettings();
    const ids = Array.isArray(settings.admin_tg_ids)
      ? settings.admin_tg_ids
      : settings.admin_tg_id
        ? [settings.admin_tg_id]
        : [];
    adminId.value = ids.join(",");
    ratePerMin.value = settings.ingest_rate_per_min || 30;
    notifyOnIngest.value = asBool(settings.notify_admin_on_ingest);
  } catch {
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

const actionBusy = ref<string | null>(null);

async function saveAdmin() {
  if (actionBusy.value) return;
  actionBusy.value = "admin";
  try {
    await api.putSettings({ admin_tg_id: adminId.value.trim() });
    adminId.value = normalizeAdminIds(adminId.value);
    showToast(t("common.save"));
  } catch (e: any) {
    showToast(e?.message || t("common.failed"), "error");
  } finally {
    actionBusy.value = null;
  }
}

async function saveRate() {
  if (actionBusy.value) return;
  actionBusy.value = "rate";
  try {
    await api.putSettings({ ingest_rate_per_min: ratePerMin.value });
    showToast(t("common.save"));
  } catch (e: any) {
    showToast(e?.message || t("common.failed"), "error");
  } finally {
    actionBusy.value = null;
  }
}

async function saveNotify() {
  if (actionBusy.value) return;
  actionBusy.value = "notify";
  try {
    await api.putSettings({ notify_admin_on_ingest: notifyOnIngest.value });
    showToast(t("access.notifySaved"));
  } catch (e: any) {
    showToast(e?.message || t("common.failed"), "error");
  } finally {
    actionBusy.value = null;
  }
}

const modeBusy = ref(false);
const pendingBusyId = ref<number | null>(null);
const ruleBusyId = ref<number | null>(null);
const bulkRulesBusy = ref(false);

async function setMode(m: string) {
  if (modeBusy.value) return;
  modeBusy.value = true;
  try {
    mode.value = (await api.setMode(m)).mode;
    showToast(t("access.modeSet", { mode: modeLabel(mode.value) }));
  } catch (e: any) {
    showToast(e?.message || t("common.failed"), "error");
  } finally {
    modeBusy.value = false;
  }
}

async function approve(id: number) {
  if (pendingBusyId.value != null) return;
  pendingBusyId.value = id;
  try {
    await api.approve(id);
    await load();
  } catch (e: any) {
    showToast(e?.message || t("common.failed"), "error");
  } finally {
    pendingBusyId.value = null;
  }
}

async function deny(id: number) {
  if (pendingBusyId.value != null) return;
  pendingBusyId.value = id;
  try {
    await api.deny(id);
    await load();
  } catch (e: any) {
    showToast(e?.message || t("common.failed"), "error");
  } finally {
    pendingBusyId.value = null;
  }
}

async function addRule() {
  if (actionBusy.value) return;
  actionBusy.value = "rule";
  try {
    await api.addRule({
      kind: form.kind,
      tg_id: form.tg_id ? Number(form.tg_id) : null,
      action: form.action,
    });
    form.tg_id = "";
    await load();
    showToast(t("access.ruleAdded"));
  } catch (e: any) {
    showToast(e?.message || t("common.failed"), "error");
  } finally {
    actionBusy.value = null;
  }
}

async function delRule(id: number) {
  if (ruleBusyId.value != null) return;
  ruleBusyId.value = id;
  try {
    await api.delRule(id);
    selectedRules.value = selectedRules.value.filter((v) => v !== id);
    await load();
  } catch (e: any) {
    showToast(e?.message || t("common.failed"), "error");
  } finally {
    ruleBusyId.value = null;
  }
}

function toggleRule(id: number) {
  selectedRules.value = selectedRules.value.includes(id)
    ? selectedRules.value.filter((v) => v !== id)
    : [...selectedRules.value, id];
}

function toggleAllRules() {
  const ids = filteredRules.value.map((r) => r.id);
  const allSelected = ids.length > 0 && ids.every((id) => selectedRules.value.includes(id));
  selectedRules.value = allSelected ? [] : ids;
}

async function bulkDeleteRules() {
  const count = selectedRules.value.length;
  if (!count) return;
  const ok = await confirmDialog({
    message: t("access.bulkDeleteConfirm", { count }),
    danger: true,
    confirmLabel: t("common.delete"),
  });
  if (!ok || bulkRulesBusy.value) return;
  bulkRulesBusy.value = true;
  try {
    const results = await Promise.allSettled(
      selectedRules.value.map((id) => api.delRule(id)),
    );
    const failed = results.filter((item) => item.status === "rejected").length;
    selectedRules.value = [];
    await load();
    if (failed) {
      showToast(t("access.bulkPartialFailed", { failed }), "error");
    } else {
      showToast(t("access.bulkDeleted", { count }));
    }
  } catch (e: any) {
    showToast(e?.message || t("common.failed"), "error");
  } finally {
    bulkRulesBusy.value = false;
  }
}

const auditPageNumber = computed(() => Math.floor(auditOffset.value / auditLimit.value) + 1);
const auditPageCount = computed(() => Math.max(1, Math.ceil(auditTotal.value / auditLimit.value)));
const auditRangeStart = computed(() => (audit.value.length ? auditOffset.value + 1 : 0));
const auditRangeEnd = computed(() =>
  Math.min(auditOffset.value + audit.value.length, auditTotal.value),
);

function auditQuery(offset: number) {
  const query: Record<string, string | number> = { limit: auditLimit.value, offset };
  if (auditFilter.q.trim()) query.q = auditFilter.q.trim();
  if (auditFilter.action !== "all") query.action = auditFilter.action;
  if (auditFilter.actor.trim()) query.actor = auditFilter.actor.trim();
  if (auditFilter.category !== "all") query.category = auditFilter.category;
  if (auditFilter.since) query.since = auditFilter.since;
  if (auditFilter.until) query.until = auditFilter.until;
  return query;
}

async function loadAudit(offset = auditOffset.value) {
  const requestId = ++auditSeq;
  auditLoading.value = true;
  auditFailed.value = false;
  try {
    const page = await api.getAudit(auditQuery(Math.max(0, offset)));
    if (requestId !== auditSeq) return;
    audit.value = page.items;
    auditTotal.value = page.total;
    auditNext.value = page.next_offset;
    auditOffset.value = Math.max(0, offset);
  } catch {
    if (requestId === auditSeq) auditFailed.value = true;
  } finally {
    if (requestId === auditSeq) auditLoading.value = false;
  }
}

function searchAudit() {
  loadAudit(0);
}

function resetAuditFilters() {
  auditFilter.q = "";
  auditFilter.action = "all";
  auditFilter.actor = "";
  auditFilter.category = "all";
  auditFilter.since = "";
  auditFilter.until = "";
  loadAudit(0);
}

function auditPrev() {
  loadAudit(Math.max(0, auditOffset.value - auditLimit.value));
}

function auditNextPage() {
  if (auditNext.value != null) loadAudit(auditNext.value);
}

function changeAuditLimit() {
  loadAudit(0);
}

async function copyAuditDetail(detail: string | null | undefined) {
  if (!detail) return;
  try {
    await navigator.clipboard.writeText(detail);
    showToast(t("access.auditCopied"));
  } catch {
    showToast(t("common.failed"), "error");
  }
}

async function exportAudit() {
  try {
    const blob = await api.exportAudit(auditQuery(auditOffset.value));
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `vaultpup-audit-${new Date().toISOString().slice(0, 10)}.csv`;
    anchor.click();
    URL.revokeObjectURL(url);
  } catch (e: any) {
    showToast(e?.message || t("common.failed"), "error");
  }
}

onMounted(load);
</script>

<template>
  <div class="flex h-full flex-col">
    <PageHeader :title="t('access.title')">
      <template #actions>
        <IconButton
          icon="refresh"
          :label="t('common.refresh')"
          :disabled="loading"
          @click="load"
        />
      </template>
    </PageHeader>

    <div class="border-b border-line/50 bg-panel/70 px-4 backdrop-blur-xl sm:px-6">
      <div
        class="workspace-wide flex gap-1 overflow-x-auto overflow-y-hidden py-2"
        role="tablist"
        :aria-label="t('access.tabsLabel')"
      >
        <button
          v-for="(tab, index) in accessTabs"
          :key="tab.key"
          :ref="(el) => setAccessTabButton(el, index)"
          type="button"
          class="shrink-0 rounded-full px-3.5 py-1.5 text-body transition-colors"
          :class="
            activeTab === tab.key
              ? 'bg-accent/10 font-medium text-accent'
              : 'text-muted hover:bg-panel2/60 hover:text-fg2'
          "
          role="tab"
          :aria-selected="activeTab === tab.key"
          :tabindex="activeTab === tab.key ? 0 : -1"
          @click="setTab(tab.key)"
          @keydown="onAccessTabKeydown($event, index)"
        >
          {{ tab.label }}
        </button>
      </div>
    </div>

    <div class="min-h-0 flex-1 overflow-y-auto px-4 py-5 sm:px-6 sm:py-6">
    <ListSkeleton v-if="loading" variant="rows" :count="4" :label="t('common.loading')" />
    <ErrorState
      v-else-if="failed"
      :title="t('access.loadFailed')"
      :retry-label="t('common.retry')"
      @retry="load"
    />
    <template v-else>

    <div class="workspace-wide space-y-4">
    <SecurityPanel v-if="activeTab === 'security'" />
    <template v-if="activeTab === 'policy'">
    <section class="card space-y-2">
      <h3 class="text-body font-semibold">{{ t("access.modeTitle") }}</h3>
      <div class="grid gap-2 sm:grid-cols-3">
        <button
          v-for="m in modes"
          :key="m"
          type="button"
          class="rounded-xl border bg-panel2/40 p-3 text-left transition-colors"
          :class="
            mode === m
              ? 'border-accent ring-1 ring-accent'
              : 'border-line hover:border-fg2/40'
          "
          :aria-pressed="mode === m"
          :disabled="modeBusy"
          @click="setMode(m)"
        >
          <span class="block text-body font-medium">{{ modeLabel(m) }}</span>
          <span class="mt-1 block text-meta text-muted">{{ modeDesc(m) }}</span>
        </button>
      </div>
      <p class="text-meta text-fg2" role="status" aria-live="polite">{{ modeNote }}</p>
    </section>

    <div class="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
    <section class="card space-y-2">
      <div class="flex items-center gap-1.5">
        <h3 class="text-body font-semibold">{{ t("access.adminTitle") }}</h3>
        <InfoTip :content="t('access.adminHint')" />
      </div>
      <div class="flex flex-wrap items-end gap-2">
        <div class="min-w-0 flex-1 sm:max-w-56">
          <label class="label" for="access-admin-id">{{ t("access.adminId") }}</label>
          <input
            id="access-admin-id"
            v-model="adminId"
            class="input font-mono"
            :placeholder="t('access.adminIdPlaceholder')"
            autocomplete="off"
            :aria-label="t('access.adminId')"
          />
        </div>
        <AppButton variant="primary" @click="saveAdmin">{{ t("access.saveAdmin") }}</AppButton>
      </div>
    </section>

    <section class="card space-y-2">
      <div class="flex items-center gap-1.5">
        <h3 class="text-body font-semibold">{{ t("access.rateTitle") }}</h3>
        <InfoTip :content="t('access.rateHint')" />
      </div>
      <div class="flex flex-wrap items-end gap-2">
        <div class="w-32">
          <label class="label" for="access-rate">{{ t("access.ratePerMin") }}</label>
          <input
            id="access-rate"
            v-model="ratePerMin"
            type="number"
            min="1"
            class="input"
            :aria-label="t('access.ratePerMin')"
          />
        </div>
        <AppButton variant="primary" @click="saveRate">{{ t("access.saveRate") }}</AppButton>
      </div>
    </section>

    <section class="card space-y-2">
      <div class="flex items-center gap-1.5">
        <h3 class="text-body font-semibold">{{ t("access.notifyTitle") }}</h3>
        <InfoTip :content="t('access.notifyHint')" />
      </div>
      <label class="flex items-center gap-2 text-body text-fg2">
        <input
          v-model="notifyOnIngest"
          type="checkbox"
          class="h-4 w-4 accent-accent"
        />
        {{ t("access.notifyLabel") }}
      </label>
      <div>
        <AppButton variant="primary" @click="saveNotify">{{ t("common.save") }}</AppButton>
      </div>
    </section>
    </div>
    </template>

    <template v-if="activeTab === 'pending'">
    <section v-if="pendingActive" class="card space-y-2">
      <div class="flex items-center justify-between gap-2">
        <h3 class="text-body font-semibold">{{ t("access.pendingTitle") }}</h3>
        <span v-if="pending.length" class="chip min-h-0 px-2 py-0.5 text-meta tabular-nums">{{ pending.length }}</span>
      </div>
      <p v-if="pending.length === 0" class="text-body text-muted">{{ t("access.noPending") }}</p>
      <ul v-else class="divide-y divide-line">
        <li v-for="p in pending" :key="p.id" class="state-layer -mx-2 flex flex-wrap items-center gap-2 rounded-lg px-2 py-2 text-body">
          <span class="chip px-2 py-0 text-meta">{{ kindLabel(p.kind) }}</span>
          <span class="mr-auto min-w-0 truncate">{{ p.title || p.username || p.tg_id }}</span>
          <span class="text-meta text-muted">{{ formatDateTime(p.last_seen) }}</span>
          <AppButton size="sm" variant="primary" :disabled="pendingBusyId === p.id" :loading="pendingBusyId === p.id" @click="approve(p.id)">{{ t("access.approve") }}</AppButton>
          <AppButton size="sm" :disabled="pendingBusyId === p.id" @click="deny(p.id)">{{ t("access.deny") }}</AppButton>
        </li>
      </ul>
    </section>
    <section v-else-if="pending.length" class="card space-y-2">
      <div class="flex items-center justify-between gap-2">
        <h3 class="text-body font-semibold">{{ t("access.pendingTitle") }}</h3>
        <span class="chip min-h-0 px-2 py-0.5 text-meta tabular-nums">{{ pending.length }}</span>
      </div>
      <p class="text-body text-fg2">{{ t("access.pendingInactive", { count: pending.length }) }}</p>
      <div>
        <AppButton size="sm" variant="primary" @click="setMode('allowlist')">
          {{ t("access.switchToAllowlist") }}
        </AppButton>
      </div>
    </section>
    </template>

    <template v-if="activeTab === 'policy'">
    <section class="card overflow-hidden !p-0">
      <div class="toolbar">
        <h3 class="toolbar-title">{{ t("access.rulesTitle") }}</h3>
        <span
          v-if="!allowRulesActive"
          class="chip border-warning/40 bg-warning/10 text-warning"
        >{{ t("access.allowRulesInactive") }}</span>
        <span v-if="filteredRules.length" class="text-meta tabular-nums text-muted">{{ filteredRules.length }}</span>
      </div>
      <div class="space-y-2 border-b border-line p-3">
        <div class="flex flex-wrap items-end gap-2">
          <div>
            <label class="label" for="access-rule-kind">{{ t("access.kind") }}</label>
            <select id="access-rule-kind" v-model="form.kind" class="input" :aria-label="t('access.kind')">
              <option value="user">{{ kindLabel("user") }}</option>
              <option value="chat">{{ kindLabel("chat") }}</option>
              <option value="channel">{{ kindLabel("channel") }}</option>
              <option value="group">{{ kindLabel("group") }}</option>
            </select>
          </div>
          <div>
            <label class="label" for="access-rule-id">{{ t("access.id") }}</label>
            <input id="access-rule-id" v-model="form.tg_id" class="input w-40 font-mono" placeholder="tg_id" :aria-label="t('access.id')" />
          </div>
          <div>
            <label class="label" for="access-rule-action">{{ t("access.action") }}</label>
            <select id="access-rule-action" v-model="form.action" class="input" :aria-label="t('access.action')">
              <option value="allow">{{ t("access.allow") }}</option>
              <option value="deny">{{ t("access.deny") }}</option>
            </select>
          </div>
          <AppButton variant="primary" @click="addRule">{{ t("access.add") }}</AppButton>
        </div>
        <p
          v-if="form.action === 'allow' && !allowRulesActive"
          class="text-meta text-warning"
        >{{ t("access.allowRuleStoredHint") }}</p>
        <div class="flex flex-wrap items-end gap-2">
          <div class="min-w-48 flex-1">
            <label class="label" for="access-rule-search">{{ t("access.search") }}</label>
            <input id="access-rule-search" v-model="ruleFilter.q" class="input" :placeholder="t('access.searchPlaceholder')" :aria-label="t('access.search')" />
          </div>
          <div>
            <label class="label" for="access-rule-filter-action">{{ t("access.action") }}</label>
            <select id="access-rule-filter-action" v-model="ruleFilter.action" class="input" :aria-label="t('access.action')">
              <option value="all">{{ t("access.all") }}</option>
              <option value="allow">{{ t("access.allow") }}</option>
              <option value="deny">{{ t("access.deny") }}</option>
            </select>
          </div>
          <div>
            <label class="label" for="access-rule-filter-scope">{{ t("access.scope") }}</label>
            <select id="access-rule-filter-scope" v-model="ruleFilter.scope" class="input" :aria-label="t('access.scope')">
              <option value="all">{{ t("access.all") }}</option>
              <option value="ingest">{{ scopeLabel("ingest") }}</option>
              <option value="sync">{{ scopeLabel("sync") }}</option>
            </select>
          </div>
          <AppButton
            variant="danger"
            :disabled="selectedRules.length === 0 || bulkRulesBusy"
            :loading="bulkRulesBusy"
            @click="bulkDeleteRules"
          >
            {{ t("access.bulkDelete", { count: selectedRules.length }) }}
          </AppButton>
        </div>
      </div>
      <div class="overflow-x-auto">
        <table class="data-table min-w-[760px]" :aria-label="t('access.rulesTitle')">
          <thead>
            <tr>
              <th class="w-8">
                <input
                  type="checkbox"
                  class="accent-accent"
                  :checked="filteredRules.length > 0 && filteredRules.every((r) => selectedRules.includes(r.id))"
                  :aria-label="t('access.selectAll')"
                  @change="toggleAllRules"
                />
              </th>
              <th>{{ t("access.kind") }}</th>
              <th>{{ t("access.name") }}</th>
              <th>{{ t("access.id") }}</th>
              <th>{{ t("access.action") }}</th>
              <th>{{ t("access.scope") }}</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in filteredRules" :key="r.id">
              <td>
                <input
                  type="checkbox"
                  class="accent-accent"
                  :checked="selectedRules.includes(r.id)"
                  :aria-label="`${t('access.selectRule')} ${r.id}`"
                  @change="toggleRule(r.id)"
                />
              </td>
              <td>{{ kindLabel(r.kind) }}</td>
              <td>
                <div class="flex items-center gap-2">
                  <Avatar
                    v-if="r.avatar_id != null"
                    :kind="r.avatar_kind === 'user' ? 'user' : 'chat'"
                    :id="r.avatar_id"
                    :name="r.display_name"
                    :size="28"
                  />
                  <div class="min-w-0">
                    <div class="truncate font-medium">
                      {{ r.display_name || r.title || r.username || r.tg_id }}
                    </div>
                    <div v-if="r.username" class="truncate text-meta text-muted">
                      {{ usernameText(r.username) }}
                    </div>
                  </div>
                </div>
              </td>
              <td class="font-mono">{{ r.tg_id }}</td>
              <td :class="r.action === 'allow' ? 'text-success' : 'text-danger'">
                {{ actionLabel(r.action) }}
                <span
                  v-if="r.action === 'allow' && !allowRulesActive"
                  class="chip ml-1 min-h-0 px-2 py-0 text-meta text-warning"
                >{{ t("access.inactive") }}</span>
              </td>
              <td>{{ scopeLabel(r.scope) }}</td>
              <td class="text-right">
                <button class="text-meta text-danger transition-colors hover:underline disabled:opacity-50" :disabled="ruleBusyId === r.id" @click="delRule(r.id)">
                  {{ t("common.delete") }}
                </button>
              </td>
            </tr>
            <tr v-if="filteredRules.length === 0">
              <td colspan="7" class="py-3 text-center text-meta text-muted">{{ t("access.noRules") }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
    </template>

    <template v-if="activeTab === 'audit'">
    <section class="card space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h3 class="text-body font-semibold">{{ t("access.auditTitle") }}</h3>
        <div class="flex flex-wrap items-center gap-2">
          <span
            v-if="!auditLoading && !auditFailed"
            class="chip min-h-0 px-2 py-0.5 text-meta tabular-nums"
          >
            {{ t("access.auditTotal", { total: auditTotal }) }}
          </span>
          <AppButton
            class="min-h-[44px] sm:min-h-control-lg"
            :disabled="auditLoading || auditFailed || auditTotal === 0"
            @click="exportAudit"
          >
            {{ t("access.auditExport") }}
          </AppButton>
        </div>
      </div>

      <form class="grid gap-2 sm:grid-cols-2 xl:grid-cols-4" @submit.prevent="searchAudit">
        <div class="sm:col-span-2">
          <label class="label" for="access-audit-search">{{ t("access.auditSearch") }}</label>
          <input
            id="access-audit-search"
            v-model="auditFilter.q"
            class="input min-h-[44px] sm:min-h-control-lg"
            :placeholder="t('access.auditSearchPlaceholder')"
            :aria-label="t('access.auditSearch')"
          />
        </div>
        <div>
          <label class="label" for="access-audit-category">{{ t("access.auditCategory") }}</label>
          <select id="access-audit-category" v-model="auditFilter.category" class="input min-h-[44px] sm:min-h-control-lg">
            <option v-for="category in auditCategories" :key="category" :value="category">
              {{ auditCategoryLabel(category) }}
            </option>
          </select>
        </div>
        <div>
          <label class="label" for="access-audit-action">{{ t("access.auditAction") }}</label>
          <select
            id="access-audit-action"
            v-model="auditFilter.action"
            class="input min-h-[44px] sm:min-h-control-lg"
            :aria-label="t('access.auditAction')"
          >
            <option value="all">{{ t("access.all") }}</option>
            <option v-for="action in auditActions" :key="action" :value="action">
              {{ auditActionLabel(action) }}
            </option>
          </select>
        </div>
        <div>
          <label class="label" for="access-audit-actor">{{ t("access.auditActor") }}</label>
          <input
            id="access-audit-actor"
            v-model="auditFilter.actor"
            class="input min-h-[44px] sm:min-h-control-lg"
            :placeholder="t('access.auditActorPlaceholder')"
            :aria-label="t('access.auditActor')"
          />
        </div>
        <div>
          <label class="label" for="access-audit-since">{{ t("access.auditSince") }}</label>
          <input id="access-audit-since" v-model="auditFilter.since" type="date" class="input min-h-[44px] sm:min-h-control-lg" />
        </div>
        <div>
          <label class="label" for="access-audit-until">{{ t("access.auditUntil") }}</label>
          <input id="access-audit-until" v-model="auditFilter.until" type="date" class="input min-h-[44px] sm:min-h-control-lg" />
        </div>
        <div class="flex flex-wrap items-end gap-2 sm:col-span-2">
          <AppButton type="submit" variant="primary" class="min-h-[44px] sm:min-h-control-lg">
            {{ t("access.auditSearchButton") }}
          </AppButton>
          <AppButton class="min-h-[44px] sm:min-h-control-lg" @click="resetAuditFilters">
            {{ t("access.auditReset") }}
          </AppButton>
        </div>
      </form>

      <ListSkeleton v-if="auditLoading" variant="rows" :count="3" :label="t('common.loading')" />
      <div
        v-else-if="auditFailed"
        class="flex flex-wrap items-center gap-2 rounded-lg bg-danger/10 px-3 py-2 text-body text-danger"
        role="alert"
      >
        <span class="mr-auto">{{ t("access.auditLoadFailed") }}</span>
        <AppButton class="min-h-[44px] sm:min-h-control-lg" @click="loadAudit(auditOffset)">
          {{ t("common.retry") }}
        </AppButton>
      </div>
      <EmptyState
        v-else-if="audit.length === 0"
        icon="clock"
        :title="t('access.auditEmpty')"
      />
      <div v-else class="space-y-4">
        <section v-for="[day, rows] in auditGroups" :key="day">
          <h4 class="mb-1 text-meta font-semibold uppercase tracking-[0.08em] text-muted">
            {{ day }}
          </h4>
          <ul class="divide-y divide-line">
            <li v-for="a in rows" :key="a.id" class="flex gap-3 py-3">
              <span class="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-panel2">
                <AppIcon :name="auditIcon(a.action)" :size="16" :class="auditTone(a.action)" />
              </span>
              <div class="min-w-0 flex-1 space-y-1">
                <div class="flex flex-wrap items-center gap-2">
                  <span class="text-body font-medium" :class="auditTone(a.action)">
                    {{ auditActionLabel(a.action) }}
                  </span>
                  <span v-if="a.actor" class="chip min-h-0 px-2 py-0 text-meta">
                    {{ a.actor }}
                  </span>
                  <span class="ml-auto text-meta tabular-nums text-muted">
                    {{ formatTime(a.created_at) }}
                  </span>
                </div>
                <div
                  v-if="a.target || auditEntries(a.detail, a.action).length"
                  class="space-y-1 text-meta text-muted"
                >
                  <router-link
                    v-if="auditTargetHref(a.target)"
                    :to="auditTargetHref(a.target) || ''"
                    class="text-accent hover:underline"
                  >{{ auditTargetLabel(a.target || "") }}</router-link>
                  <span v-else-if="a.target">{{ auditTargetLabel(a.target) }}</span>
                  <dl class="grid gap-1 sm:grid-cols-2">
                    <div
                      v-for="(entry, index) in auditEntries(a.detail, a.action)"
                      :key="`${a.id}-${index}`"
                      class="min-w-0 rounded-md bg-panel2/50 px-2 py-1"
                    >
                      <dt v-if="entry.label" class="text-caption text-muted">{{ entry.label }}</dt>
                      <dd class="break-words text-fg2">
                        {{ entry.value.length > 160 ? `${entry.value.slice(0, 160)}…` : entry.value }}
                      </dd>
                    </div>
                  </dl>
                </div>
                <details v-if="a.detail" class="group">
                  <summary class="cursor-pointer select-none text-meta text-muted">
                    {{ t("access.auditRaw") }}
                  </summary>
                  <div class="mt-1 flex flex-wrap items-start gap-2">
                    <pre class="min-w-0 flex-1 whitespace-pre-wrap break-words rounded bg-panel2 px-2 py-1 font-mono text-meta">{{ a.detail }}</pre>
                    <button
                      type="button"
                      class="text-meta text-accent transition-colors hover:underline"
                      @click="copyAuditDetail(a.detail)"
                    >
                      {{ t("access.auditCopy") }}
                    </button>
                  </div>
                </details>
              </div>
            </li>
          </ul>
        </section>
      </div>

      <div
        v-if="!auditLoading && !auditFailed"
        class="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-2"
      >
        <div class="flex flex-wrap items-center gap-3">
          <span class="text-meta tabular-nums text-muted">
            {{ t("access.auditRange", { start: auditRangeStart, end: auditRangeEnd, total: auditTotal }) }}
          </span>
          <span class="text-meta tabular-nums text-muted">
            {{ t("access.auditPage", { page: auditPageNumber, pages: auditPageCount }) }}
          </span>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <label class="flex items-center gap-1 text-meta text-muted">
            <span>{{ t("access.auditPageSize") }}</span>
            <select
              v-model.number="auditLimit"
              class="input min-h-[44px] w-20 sm:min-h-control-lg"
              :aria-label="t('access.auditPageSize')"
              @change="changeAuditLimit"
            >
              <option v-for="size in auditPageSizes" :key="size" :value="size">{{ size }}</option>
            </select>
          </label>
          <AppButton
            class="min-h-[44px] sm:min-h-control-lg"
            :disabled="auditOffset <= 0"
            @click="auditPrev"
          >
            {{ t("access.auditPrev") }}
          </AppButton>
          <AppButton
            class="min-h-[44px] sm:min-h-control-lg"
            :disabled="auditNext == null"
            @click="auditNextPage"
          >
            {{ t("access.auditNext") }}
          </AppButton>
        </div>
      </div>
    </section>
    </template>
    </div>
    </template>
    </div>
  </div>
</template>
