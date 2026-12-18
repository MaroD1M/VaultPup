import { ref } from "vue";
import { api, type SourceChat } from "./api";

const chats = ref<SourceChat[]>([]);
const loaded = ref(false);
const loading = ref(false);
const initialLoading = ref(false);
const refreshing = ref(false);
const failed = ref(false);
const lastLoadedAt = ref(0);
let pending: Promise<SourceChat[]> | null = null;
let requestSeq = 0;
let trailingRefresh = false;
let invalidateTimer: ReturnType<typeof setTimeout> | undefined;

async function startLoad(): Promise<SourceChat[]> {
  if (pending) return pending;
  const seq = ++requestSeq;
  const initial = !loaded.value && chats.value.length === 0;
  initialLoading.value = initial;
  refreshing.value = !initial;
  loading.value = true;
  failed.value = false;
  let request: Promise<SourceChat[]> | null = null;
  request = (async () => {
    try {
      const items = (await api.listChats(200)).items || [];
      if (seq !== requestSeq) return chats.value;
      chats.value = items;
      loaded.value = true;
      lastLoadedAt.value = Date.now();
      return items;
    } catch {
      if (seq === requestSeq) {
        failed.value = true;
        if (!loaded.value) chats.value = [];
      }
      return chats.value;
    } finally {
      if (request && pending === request) pending = null;
      if (seq === requestSeq) {
        loading.value = false;
        initialLoading.value = false;
        refreshing.value = false;
        if (trailingRefresh) {
          trailingRefresh = false;
          void startLoad();
        }
      }
    }
  })();
  pending = request;
  return request;
}

export async function loadSourceChats(force = false): Promise<SourceChat[]> {
  if (loaded.value && !force) return chats.value;
  if (pending) {
    if (force) trailingRefresh = true;
    return pending;
  }
  return startLoad();
}

function clearInvalidateTimer(): void {
  if (invalidateTimer) {
    clearTimeout(invalidateTimer);
    invalidateTimer = undefined;
  }
}

export function refreshSourceChats(): Promise<SourceChat[]> {
  clearInvalidateTimer();
  if (pending) {
    trailingRefresh = true;
    return pending;
  }
  return startLoad();
}

export function ensureSourceChats(maxAge = 15_000): Promise<SourceChat[]> {
  clearInvalidateTimer();
  if (pending) return pending;
  if (loaded.value && Date.now() - lastLoadedAt.value < maxAge) {
    return Promise.resolve(chats.value);
  }
  return startLoad();
}

export function invalidateSourceChats(delay = 180): void {
  clearInvalidateTimer();
  invalidateTimer = setTimeout(() => {
    invalidateTimer = undefined;
    if (pending) trailingRefresh = true;
    else void startLoad();
  }, delay);
}

export function useSourceChats() {
  return {
    chats,
    loaded,
    loading,
    initialLoading,
    refreshing,
    failed,
    loadSourceChats,
    refreshSourceChats,
    ensureSourceChats,
    invalidateSourceChats,
  };
}
