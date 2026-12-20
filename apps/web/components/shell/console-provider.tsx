"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Tooltip } from "radix-ui";
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import type { Scope, ScopeCatalog } from "@/lib/scope";
import type { PreviewState } from "@/lib/service";
import { changeScope, DEFAULT_SCOPE, scopeCatalog } from "@/mocks/scope";

interface ConsoleContext {
  scope: Scope;
  catalog: ScopeCatalog;
  setScope: (change: Partial<Scope>) => void;
  preview: PreviewState;
  setPreview: (state: PreviewState) => void;
}

const Context = createContext<ConsoleContext | null>(null);

export function useConsole() {
  const value = useContext(Context);
  if (!value) throw new Error("useConsole must be used inside ConsoleProvider");
  return value;
}

export function ConsoleProvider({ children }: { children: ReactNode }) {
  const [client] = useState(
    () => new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false, staleTime: 60_000 } } }),
  );
  const [scope, setScopeState] = useState(DEFAULT_SCOPE);
  const [preview, setPreview] = useState<PreviewState>("default");

  const setScope = useCallback(
    (change: Partial<Scope>) => {
      // A different organisation must never see anything cached for the last one.
      if (change.organizationId && change.organizationId !== scope.organizationId) client.clear();
      setScopeState((current) => changeScope(current, change));
    },
    [client, scope.organizationId],
  );
  const value = useMemo(
    () => ({ scope, catalog: scopeCatalog(scope), setScope, preview, setPreview }),
    [scope, setScope, preview],
  );

  return (
    <QueryClientProvider client={client}>
      <Tooltip.Provider delayDuration={200}>
        <Context.Provider value={value}>{children}</Context.Provider>
      </Tooltip.Provider>
    </QueryClientProvider>
  );
}
