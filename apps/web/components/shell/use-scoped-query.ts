"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import type { Scope } from "@/lib/scope";
import type { PreviewState } from "@/lib/service";
import { useConsole } from "./console-provider";

type Fetcher<T> = (scope: Scope, preview: PreviewState, signal?: AbortSignal) => Promise<T>;

/**
 * Loads data for the current scope. Pages that use the same name share one
 * result. `input` holds filters: changing it keeps the last view while it reloads.
 */
export function useScopedQuery<T>(name: string, fetcher: Fetcher<T>, input: unknown = null) {
  const { scope, preview } = useConsole();
  return useQuery<T>({
    queryKey: [name, scope, preview, input],
    queryFn: ({ signal }) => fetcher(scope, preview, signal),
    // Keep the last view while filters reload, but never across organisations
    // or brands, for a different record, or when a reviewer asks for a specific state.
    placeholderData: (previous, query) => {
      const key = query?.queryKey as [string, Scope, PreviewState, unknown] | undefined;
      const sameTenant = key?.[0] === name && key[1].organizationId === scope.organizationId && key[1].brandId === scope.brandId;
      return sameTenant && key?.[2] === preview ? keepPreviousData(previous) : undefined;
    },
  });
}
