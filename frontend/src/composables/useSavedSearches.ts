import { computed } from "vue";
import { useMutation, useQuery, useQueryClient } from "@tanstack/vue-query";
import { api, type SavedSearch } from "../lib/api";

const QUERY_KEY = ["saved-searches"] as const;

export function useSavedSearches() {
  const queryClient = useQueryClient();
  const list = useQuery({
    queryKey: QUERY_KEY,
    queryFn: () => api.listSavedSearches(),
    staleTime: 30_000,
  });

  const invalidate = () => queryClient.invalidateQueries({ queryKey: QUERY_KEY });

  const create = useMutation({
    mutationFn: (payload: { name: string; query: string; filters: Record<string, unknown> }) =>
      api.createSavedSearch(payload.name, payload.query, payload.filters),
    onSuccess: invalidate,
  });

  const update = useMutation({
    mutationFn: (payload: { id: number; body: Record<string, unknown> }) =>
      api.updateSavedSearch(payload.id, payload.body),
    onSuccess: invalidate,
  });

  const remove = useMutation({
    mutationFn: (id: number) => api.deleteSavedSearch(id),
    onSuccess: invalidate,
  });

  return {
    searches: computed<SavedSearch[]>(() => list.data.value?.items ?? []),
    isLoading: computed(() => list.isPending.value),
    error: computed(() => list.error.value),
    create,
    update,
    remove,
  };
}
