<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { api, type SecurityEventItem, type SecuritySummary } from "../../lib/api";
import { confirmDialog } from "../../lib/confirm";
import { useI18n } from "../../lib/i18n";
import { showToast } from "../../lib/toast";
import { formatDateTime } from "../../lib/datetime";
import AppButton from "../ui/AppButton.vue";
import Avatar from "../Avatar.vue";
import EmptyState from "../ui/EmptyState.vue";
import ErrorState from "../ui/ErrorState.vue";
import InfoTip from "../ui/InfoTip.vue";
import ListSkeleton from "../ui/ListSkeleton.vue";

const { t } = useI18n();
const items = ref<SecurityEventItem[]>([]);
const summary = ref<SecuritySummary | null>(null);
const total = ref(0);
const nextOffset = ref<number | null>(null);
const offset = ref(0);
const limit = ref(20);
const pageSizes = [20, 50, 100];
const loading = ref(true);
const failed = ref(false);
const busy = ref(false);
const selected = ref<Set<number>>(new Set());
const retentionDays = ref<number | string>(30);
const filter = reactive({ q: "", status: "observed", event_type: "all", days: "all" });
let loadSeq = 0;

const pageNumber = computed(() => Math.floor(offset.value / limit.value) + 1);
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / limit.value)));
const selectedCount = computed(() => selected.value.size);
const selectableItems = computed(() =>
  items.value.filter((item) => item.status === "observed"),
);
const allSelected = computed(
  () =>
    selectableItems.value.length > 0 &&
    selectableItems.value.every((item) => selected.value.has(item.id)),
);
const emptyTitle = computed(() =>
  filter.status === "observed" ? t("security.emptyObserved") : t("security.empty"),
);

function eventLabel(value: string): string {
  return t(`security.event${value.charAt(0).toUpperCase()}${value.slice(1)}`);
}

function kindLabel(value: string): string {
  if (value === "group") return t("security.kindGroup");
  if (value === "channel") return t("security.kindChannel");
  return t("security.kindUser");
}

function statusLabel(value: string): string {
  if (value === "ignored") return t("security.statusIgnored");
  if (value === "allowlisted") return t("security.statusAllowlisted");
  if (value === "denied") return t("security.statusDenied");
  return t("security.statusObserved");
}

function riskLabel(value: string): string {
  const map: Record<string, string> = {
    command: "security.riskCommand",
    media: "security.riskMedia",
    large_media: "security.riskLargeMedia",
    anonymous: "security.riskAnonymous",
    burst: "security.riskBurst",
  };
  return map[value] ? t(map[value]) : value;
}

function displayName(item: SecurityEventItem): string {
  if (item.display_name) return item.display_name;
  if (item.username) return item.username.startsWith("@") ? item.username : `@${item.username}`;
  if (item.target_id != null) return `${kindLabel(item.kind)} #${item.target_id}`;
  return t("common.unknown");
}

function formatBytes(value: number): string {
  if (!value) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let size = value;
  let index = 0;
  while (size >= 1024 && index < units.length - 1) {
    size /= 1024;
    index += 1;
  }
  return `${size.toFixed(index === 0 ? 0 : 1)} ${units[index]}`;
}

function query(offsetValue: number) {
  const params: Record<string, string | number> = {
    limit: limit.value,
    offset: Math.max(0, offsetValue),
  };
  if (filter.q.trim()) params.q = filter.q.trim();
  if (filter.status !== "all") params.status = filter.status;
  if (filter.event_type !== "all") params.event_type = filter.event_type;
  if (filter.days !== "all") params.days = Number(filter.days);
  return params;
}

async function load(offsetValue = offset.value) {
  const requestId = ++loadSeq;
  loading.value = true;
  failed.value = false;
  try {
    const page = await api.getSecurityEvents(query(offsetValue));
    if (requestId !== loadSeq) return;
    items.value = page.items;
    summary.value = page.summary;
    total.value = page.total;
    nextOffset.value = page.next_offset;
    offset.value = Math.max(0, offsetValue);
    const visible = new Set(page.items.map((item) => item.id));
    selected.value = new Set([...selected.value].filter((id) => visible.has(id)));
  } catch {
    if (requestId === loadSeq) failed.value = true;
  } finally {
    if (requestId === loadSeq) loading.value = false;
  }
}

function toggleSelect(id: number) {
  const next = new Set(selected.value);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  selected.value = next;
}

function toggleAll() {
  selected.value = allSelected.value
    ? new Set()
    : new Set(selectableItems.value.map((item) => item.id));
}

function search() {
  load(0);
}

function resetFilters() {
  filter.q = "";
  filter.status = "observed";
  filter.event_type = "all";
  filter.days = "all";
  load(0);
}

function prevPage() {
  load(Math.max(0, offset.value - limit.value));
}

function nextPage() {
  if (nextOffset.value != null) load(nextOffset.value);
}

function changeLimit() {
  load(0);
}

async function act(
  item: SecurityEventItem,
  action: "ignore" | "allow" | "deny" | "delete",
) {
  busy.value = true;
  try {
    if (action === "ignore") {
      await api.securityIgnore(item.id);
      showToast(t("security.ignoreDone"));
    } else if (action === "allow") {
      await api.securityAllow(item.id);
      showToast(t("security.allowDone"));
    } else if (action === "deny") {
      await api.securityDeny(item.id);
      showToast(t("security.denyDone"));
    } else {
      const ok = await confirmDialog({
        message: t("security.deleteConfirm"),
        danger: true,
        confirmLabel: t("common.delete"),
      });
      if (!ok) return;
      await api.deleteSecurityEvent(item.id);
      showToast(t("security.deleted"));
    }
    await load();
  } catch (e: any) {
    showToast(e?.message || t("common.failed"), "error");
  } finally {
    busy.value = false;
  }
}

async function bulk(action: "ignore" | "allow" | "deny") {
  const ids = [...selected.value];
  if (!ids.length) return;
  const ok = await confirmDialog({
    message: t("security.bulkConfirm", { count: ids.length, action: t(`security.${action}`) }),
    danger: action === "deny",
  });
  if (!ok) return;
  busy.value = true;
  try {
    await Promise.all(
      ids.map((id) =>
        action === "ignore"
          ? api.securityIgnore(id)
          : action === "allow"
            ? api.securityAllow(id)
            : api.securityDeny(id),
      ),
    );
    showToast(t("security.bulkDone", { count: ids.length }));
    selected.value = new Set();
    await load();
  } catch (e: any) {
    showToast(e?.message || t("common.failed"), "error");
  } finally {
    busy.value = false;
  }
}

async function clearObserved() {
  const ok = await confirmDialog({
    message: t("security.clearConfirm"),
    danger: true,
    confirmLabel: t("security.clear"),
  });
  if (!ok) return;
  try {
    const result = await api.clearSecurityEvents("observed");
    showToast(t("security.cleared", { count: result.removed }));
    selected.value = new Set();
    await load(0);
  } catch (e: any) {
    showToast(e?.message || t("common.failed"), "error");
  }
}

async function exportCsv() {
  try {
    const blob = await api.exportSecurity(query(0));
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `vaultpup-security-${new Date().toISOString().slice(0, 10)}.csv`;
    anchor.click();
    URL.revokeObjectURL(url);
  } catch {
    showToast(t("security.exportFailed"), "error");
  }
}

async function saveRetention() {
  try {
    await api.updateSettings({ security_retention_days: Number(retentionDays.value) });
    showToast(t("security.retentionSaved"));
  } catch (e: any) {
    showToast(e?.message || t("common.failed"), "error");
  }
}

async function loadRetention() {
  try {
    const settings = (await api.getSettings()) as Record<string, unknown>;
    if (typeof settings.security_retention_days === "number") {
      retentionDays.value = settings.security_retention_days;
    }
  } catch {
    /* ignore */
  }
}

onMounted(async () => {
  await Promise.all([load(0), loadRetention()]);
});
</script>

<template>
  <div class="space-y-4">
    <section v-if="summary" class="card">
      <div class="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div>
          <p class="text-meta text-muted">{{ t("security.totalSources") }}</p>
          <p class="text-xl font-semibold tabular-nums">{{ summary.total_sources }}</p>
        </div>
        <div>
          <p class="text-meta text-muted">{{ t("security.observedSources") }}</p>
          <p class="text-xl font-semibold tabular-nums">{{ summary.observed_sources }}</p>
        </div>
        <div>
          <p class="text-meta text-muted">{{ t("security.observedEvents") }}</p>
          <p class="text-xl font-semibold tabular-nums">{{ summary.observed_events }}</p>
        </div>
        <div>
          <p class="text-meta text-muted">{{ t("security.riskSources") }}</p>
          <p class="text-xl font-semibold tabular-nums">{{ summary.risk_sources }}</p>
        </div>
      </div>
      <details class="mt-3 border-t border-line pt-2">
        <summary class="cursor-pointer select-none text-meta text-muted">
          {{ t("security.retention") }} · {{ retentionDays }}d
        </summary>
        <div class="mt-2 flex flex-wrap items-end gap-2">
          <div class="w-32">
            <label class="label" for="security-retention">{{ t("security.retentionDays") }}</label>
            <input
              id="security-retention"
              v-model="retentionDays"
              type="number"
              min="0"
              max="3650"
              class="input"
            />
          </div>
          <AppButton variant="primary" @click="saveRetention">{{ t("common.save") }}</AppButton>
          <span class="text-meta text-muted">{{ t("security.retentionHint") }}</span>
        </div>
      </details>
    </section>

    <section class="card space-y-2">
      <div class="flex items-center gap-1.5">
        <h3 class="text-body font-semibold">{{ t("security.strictTitle") }}</h3>
        <InfoTip :content="t('security.hint')" />
      </div>
      <p class="text-body text-fg2">{{ t("security.strictHint") }}</p>
    </section>

    <section class="card space-y-3">
      <div class="flex flex-wrap items-end gap-2">
        <div class="min-w-0 flex-1 sm:max-w-64">
          <label class="label" for="security-q">{{ t("nav.search") }}</label>
          <input
            id="security-q"
            v-model="filter.q"
            class="input"
            :placeholder="t('security.searchPlaceholder')"
            @keyup.enter="search"
          />
        </div>
        <div>
          <label class="label" for="security-status">{{ t("security.filterStatus") }}</label>
          <select id="security-status" v-model="filter.status" class="input" @change="search">
            <option value="all">{{ t("security.filterAll") }}</option>
            <option value="observed">{{ t("security.statusObserved") }}</option>
            <option value="ignored">{{ t("security.statusIgnored") }}</option>
            <option value="allowlisted">{{ t("security.statusAllowlisted") }}</option>
            <option value="denied">{{ t("security.statusDenied") }}</option>
          </select>
        </div>
        <div>
          <label class="label" for="security-type">{{ t("security.filterType") }}</label>
          <select id="security-type" v-model="filter.event_type" class="input" @change="search">
            <option value="all">{{ t("security.filterAll") }}</option>
            <option value="message">{{ eventLabel("message") }}</option>
            <option value="command">{{ eventLabel("command") }}</option>
            <option value="forward">{{ eventLabel("forward") }}</option>
            <option value="media">{{ eventLabel("media") }}</option>
            <option value="start">{{ eventLabel("start") }}</option>
          </select>
        </div>
        <div>
          <label class="label" for="security-days">{{ t("security.lastSeen") }}</label>
          <select id="security-days" v-model="filter.days" class="input" @change="search">
            <option value="all">{{ t("security.rangeAll") }}</option>
            <option value="7">{{ t("security.rangeDays", { days: 7 }) }}</option>
            <option value="30">{{ t("security.rangeDays", { days: 30 }) }}</option>
            <option value="90">{{ t("security.rangeDays", { days: 90 }) }}</option>
          </select>
        </div>
        <AppButton variant="primary" @click="search">{{ t("nav.search") }}</AppButton>
        <AppButton @click="resetFilters">{{ t("common.refresh") }}</AppButton>
        <AppButton @click="exportCsv">{{ t("security.export") }}</AppButton>
        <AppButton variant="ghost" @click="clearObserved">{{ t("security.clear") }}</AppButton>
      </div>
    </section>

    <div
      v-if="selectedCount"
      class="sticky top-0 z-10 flex flex-wrap items-center gap-2 rounded-lg border border-line bg-panel/95 px-3 py-2 text-body shadow-depth-raised backdrop-blur"
    >
      <span class="mr-auto tabular-nums">{{ t("security.bulkSelected", { count: selectedCount }) }}</span>
      <AppButton size="sm" variant="primary" :disabled="busy" @click="bulk('allow')">
        {{ t("security.allow") }}
      </AppButton>
      <AppButton size="sm" :disabled="busy" @click="bulk('deny')">{{ t("security.deny") }}</AppButton>
      <AppButton size="sm" variant="ghost" :disabled="busy" @click="bulk('ignore')">
        {{ t("security.ignore") }}
      </AppButton>
      <AppButton size="sm" variant="ghost" @click="selected = new Set()">
        {{ t("common.cancel") }}
      </AppButton>
    </div>

    <ListSkeleton v-if="loading && !items.length" variant="rows" :count="4" :label="t('common.loading')" />
    <ErrorState
      v-else-if="failed"
      :title="t('security.loadFailed')"
      :retry-label="t('common.retry')"
      @retry="load()"
    />
    <section v-else class="card overflow-hidden p-0">
      <div class="toolbar">
        <label class="flex items-center gap-2 text-meta text-muted">
          <input
            type="checkbox"
            class="h-4 w-4 accent-accent"
            :checked="allSelected"
            :aria-label="t('security.selectAll')"
            @change="toggleAll"
          />
          <span>{{ t("security.title") }}</span>
        </label>
        <span class="text-meta tabular-nums text-muted">{{ total }}</span>
      </div>
      <EmptyState v-if="items.length === 0" icon="security" :title="emptyTitle" />
      <ul v-else class="divide-y divide-line">
        <li v-for="item in items" :key="item.id" class="space-y-2 p-3">
          <div class="flex items-start gap-3">
            <input
              v-if="item.status === 'observed'"
              type="checkbox"
              class="mt-2 h-4 w-4 shrink-0 accent-accent"
              :checked="selected.has(item.id)"
              :aria-label="t('security.selectEvent')"
              @change="toggleSelect(item.id)"
            />
            <span v-else class="mt-2 h-4 w-4 shrink-0" aria-hidden="true"></span>
            <Avatar
              :kind="item.avatar_kind"
              :id="item.avatar_id ?? item.target_id ?? 0"
              :name="displayName(item)"
              :size="36"
            />
            <div class="min-w-0 flex-1">
              <div class="flex flex-wrap items-center gap-2">
                <span class="truncate text-body font-medium">{{ displayName(item) }}</span>
                <span class="chip px-2 py-0 text-meta">{{ kindLabel(item.kind) }}</span>
                <span class="chip px-2 py-0 text-meta">{{ statusLabel(item.status) }}</span>
                <span
                  v-for="risk in item.risk_flags"
                  :key="risk"
                  class="chip px-2 py-0 text-meta text-warning"
                >
                  {{ riskLabel(risk) }}
                </span>
              </div>
              <div class="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-meta text-muted">
                <span v-if="item.username">{{ item.username }}</span>
                <span v-if="item.target_id != null">ID {{ item.target_id }}</span>
                <span>{{ t("security.count") }} {{ item.count }}</span>
                <span>{{ t("security.firstSeen") }} {{ formatDateTime(item.first_seen) }}</span>
                <span>{{ t("security.lastSeen") }} {{ formatDateTime(item.last_seen) }}</span>
              </div>
              <div class="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-meta text-fg2">
                <span>{{ t("security.filterType") }}: {{ eventLabel(item.event_type) }}</span>
                <span v-if="item.command_name">{{ t("security.command") }}: /{{ item.command_name }}</span>
                <span v-if="item.media_count">{{ t("security.mediaCount") }} {{ item.media_count }}</span>
                <span v-if="item.size_bytes">{{ t("security.size") }} {{ formatBytes(item.size_bytes) }}</span>
                <span v-if="item.text_length">{{ t("security.textLength") }} {{ item.text_length }}</span>
              </div>
            </div>
          </div>
          <div class="flex flex-wrap gap-2 pl-7">
            <template v-if="item.status === 'observed'">
              <AppButton size="sm" variant="primary" :disabled="busy" @click="act(item, 'allow')">
                {{ t("security.allow") }}
              </AppButton>
              <AppButton size="sm" :disabled="busy" @click="act(item, 'deny')">
                {{ t("security.deny") }}
              </AppButton>
              <AppButton size="sm" variant="ghost" :disabled="busy" @click="act(item, 'ignore')">
                {{ t("security.ignore") }}
              </AppButton>
            </template>
            <AppButton size="sm" variant="ghost" :disabled="busy" @click="act(item, 'delete')">
              {{ t("security.delete") }}
            </AppButton>
          </div>
        </li>
      </ul>
      <div class="flex flex-wrap items-center justify-between gap-2 border-t border-line p-3 text-meta text-muted">
        <span>{{ pageNumber }} / {{ pageCount }}</span>
        <div class="flex items-center gap-2">
          <select v-model.number="limit" class="input h-8 py-0" @change="changeLimit">
            <option v-for="size in pageSizes" :key="size" :value="size">{{ size }}</option>
          </select>
          <AppButton size="sm" :disabled="offset === 0" @click="prevPage">
            {{ t("access.auditPrev") }}
          </AppButton>
          <AppButton size="sm" :disabled="nextOffset == null" @click="nextPage">
            {{ t("access.auditNext") }}
          </AppButton>
        </div>
      </div>
    </section>
  </div>
</template>
