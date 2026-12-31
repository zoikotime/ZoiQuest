"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSyncExternalStore } from "react";
import { chosenOrganization, onPageShown, storedOrganizationId } from "@/lib/organization";
import { ApiError, api } from "@/lib/website";
import { useApiConfigured } from "./api-context";

export interface Me {
  user: { id: string; email: string; displayName: string | null; testIdentity: boolean };
  organizations: { id: string; name: string; role: "admin" | "member" }[];
}

const NOT_CONFIGURED = new ApiError(
  "Sign-in is not available yet, and no development identity is set, so no website data can be loaded.",
  503,
  "sign_in_unavailable",
  null,
);

/** The signed-in identity and the organizations it belongs to. */
export function useMe() {
  const configured = useApiConfigured();
  const query = useQuery<Me>({
    queryKey: ["zq", "me"],
    queryFn: ({ signal }) => api.get<Me>("/me", signal),
    staleTime: 60_000,
    retry: 1,
    enabled: configured,
  });
  // Without an identity nothing is requested: the pages say why instead of showing a failed request.
  if (!configured) return { data: undefined, error: NOT_CONFIGURED, isPending: false, refetch: query.refetch };
  return { data: query.data, error: query.error, isPending: query.isPending, refetch: query.refetch };
}

/** The organization this tab shows, which every page reads from and writes to. */
export function useOrganization() {
  const me = useMe();
  const chosen = useSyncExternalStore(onPageShown, storedOrganizationId, () => null);
  const organization = chosenOrganization(me.data?.organizations ?? [], chosen);
  return { me, organization, isAdmin: organization?.role === "admin" };
}

/**
 * Reads an API path inside the organization, such as /sites. Null waits. `poll` re-reads every few
 * seconds while it returns true for the data, for crawls in progress.
 */
export interface ZqResult<T> {
  data: T | undefined;
  error: Error | null;
  isPending: boolean;
  isFetching: boolean;
  refetch: () => unknown;
}

export function useZq<T>(path: string | null, poll?: (data: T) => boolean): ZqResult<T> {
  const { organization, me } = useOrganization();
  const result = useQuery<T>({
    queryKey: ["zq", organization?.id, path],
    queryFn: ({ signal }) => api.get<T>(`/orgs/${organization!.id}${path}`, signal),
    enabled: Boolean(organization && path),
    refetchInterval: (query) => (poll && query.state.data && poll(query.state.data) ? 3000 : false),
    retry: (count, error) => count < 1 && !("status" in error && Number(error.status) < 500),
  });
  // Until the identity is known, its own loading or error state stands for this read.
  const waiting = !organization && Boolean(path);
  const noOrganization = me.data && !organization ? new Error("This identity belongs to no organization.") : null;
  return {
    data: result.data,
    error: waiting ? (me.error ?? noOrganization) : result.error,
    isPending: waiting ? me.isPending && !me.error : result.isPending,
    isFetching: result.isFetching,
    refetch: waiting ? me.refetch : result.refetch,
  };
}

/** Posts to an API path inside the organization, then re-reads everything Website Intelligence shows. */
export function useZqAction<Body = unknown, Result = unknown>(path: string) {
  const { organization } = useOrganization();
  const client = useQueryClient();
  return useMutation<Result, Error, Body>({
    mutationFn: (body) => api.post<Result>(`/orgs/${organization!.id}${path}`, body ?? {}),
    onSuccess: () => client.invalidateQueries({ queryKey: ["zq", organization?.id] }),
  });
}
