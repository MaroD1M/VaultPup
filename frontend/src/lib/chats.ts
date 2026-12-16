import { ref } from "vue";
import { api, type SourceChat } from "./api";

const chats = ref<SourceChat[]>([]);
const loaded = ref(false);
const loading = ref(false);
const failed = ref(false);
let pending: Promise<SourceChat[]> | null = null;

export async function loadSourceChats(force = false): Promise<SourceChat[]> {
  if (loaded.value && !force) return chats.value;
  if (pending && !force) return pending;
  loading.value = true;
  failed.value = false;
  pending = (async () => {
    try {
      chats.value = (await api.listChats(200)).items || [];
      loaded.value = true;
      return chats.value;
    } catch {
      failed.value = true;
      if (!loaded.value) chats.value = [];
      return chats.value;
    } finally {
      loading.value = false;
      pending = null;
    }
  })();
  return pending;
}

export function refreshSourceChats(): Promise<SourceChat[]> {
  return loadSourceChats(true);
}

export function useSourceChats() {
  return { chats, loaded, loading, failed, loadSourceChats, refreshSourceChats };
}
