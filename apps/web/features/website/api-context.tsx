"use client";

import { createContext, useContext, type ReactNode } from "react";

/** Whether the console server can reach the ZoiQuest API for this user. Without it, nothing is requested. */
const Context = createContext(false);

export function ApiProvider({ configured, children }: { configured: boolean; children: ReactNode }) {
  return <Context.Provider value={configured}>{children}</Context.Provider>;
}

export const useApiConfigured = () => useContext(Context);
