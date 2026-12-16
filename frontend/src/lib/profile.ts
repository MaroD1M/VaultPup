import { ref } from "vue";
import { api, type Profile } from "./api";

const profile = ref<Profile | null>(null);
const loading = ref(false);

function pickProfile(value: Profile): Profile {
  return {
    id: value.id,
    username: value.username,
    display_name: value.display_name,
    avatar_url: value.avatar_url,
    avatar_version: value.avatar_version,
    is_admin: value.is_admin,
  };
}

export async function loadProfile(force = false): Promise<Profile | null> {
  if (profile.value && !force) return profile.value;
  loading.value = true;
  try {
    profile.value = pickProfile(await api.me());
  } catch {
    /* 未登录或临时失败时保留空资料 */
  } finally {
    loading.value = false;
  }
  return profile.value;
}

export function setProfile(next: Profile | null): void {
  profile.value = next ? pickProfile(next) : null;
}

export function useProfile() {
  return { profile, loading, loadProfile, setProfile };
}
