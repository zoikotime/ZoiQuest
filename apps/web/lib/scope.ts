import type { EvidenceClass } from "./status";

export type SurfaceId = "chatgpt-search" | "gemini-app" | "google-ai-mode" | "copilot-api";
export type SurfaceFilter = SurfaceId | "all";
export type Period = "7d" | "28d" | "12w";

/** Every query is made within a scope. */
export interface Scope {
  organizationId: string;
  brandId: string;
  market: string;
  locale: string;
  surface: SurfaceFilter;
  period: Period;
}

export type Availability = "SUPPORTED" | "CANDIDATE" | "RIGHTS_BLOCKED" | "UNSUPPORTED";

export interface ScopeOption {
  value: string;
  label: string;
  /** When set, the option is shown but cannot be chosen. */
  disabledReason?: string;
}

export interface SurfaceCapability {
  id: SurfaceId;
  label: string;
  evidenceClass: EvidenceClass;
  availability: Availability;
  reason: string;
}

export interface ScopeCatalog {
  organizations: ScopeOption[];
  brands: ScopeOption[];
  markets: ScopeOption[];
  locales: ScopeOption[];
  surfaces: SurfaceCapability[];
  periods: ScopeOption[];
}
