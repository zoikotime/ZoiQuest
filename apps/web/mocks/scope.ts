import type { Scope, ScopeCatalog, ScopeOption, SurfaceCapability } from "@/lib/scope";

/** Synthetic organisations. */
const ORGANIZATIONS: { id: string; label: string; brands: ScopeOption[] }[] = [
  {
    id: "org_demo",
    label: "Demo Organization",
    brands: [
      { value: "brand_example", label: "Example Brand" },
      { value: "brand_example_home", label: "Example Home" },
    ],
  },
  {
    id: "org_sample",
    label: "Sample Tenant",
    brands: [{ value: "brand_sample", label: "Sample Brand" }],
  },
];

const MARKETS: (ScopeOption & { locales: ScopeOption[] })[] = [
  {
    value: "US",
    label: "United States",
    locales: [
      { value: "en-US", label: "English (US)" },
      { value: "es-US", label: "Spanish (US)", disabledReason: "No approved question cohort" },
    ],
  },
  { value: "GB", label: "United Kingdom", locales: [{ value: "en-GB", label: "English (UK)" }] },
  { value: "DE", label: "Germany", locales: [{ value: "de-DE", label: "German (Germany)" }] },
  {
    value: "FR",
    label: "France",
    disabledReason: "Surface validation in progress",
    locales: [{ value: "fr-FR", label: "French (France)" }],
  },
  {
    value: "AE",
    label: "United Arab Emirates",
    disabledReason: "No supported surface",
    locales: [{ value: "ar-AE", label: "Arabic (UAE)" }],
  },
];

function surfacesFor(market: string): SurfaceCapability[] {
  return [
    {
      id: "chatgpt-search",
      label: "ChatGPT Search",
      evidenceClass: "F1",
      availability: "SUPPORTED",
      reason: "Synthetic grant for this market",
    },
    {
      id: "gemini-app",
      label: "Gemini app",
      evidenceClass: "F1",
      availability: "SUPPORTED",
      reason: "Synthetic grant for this market",
    },
    {
      id: "google-ai-mode",
      label: "Google AI Mode",
      evidenceClass: "F1",
      ...(market === "US"
        ? ({ availability: "RIGHTS_BLOCKED", reason: "No active source grant" } as const)
        : ({ availability: "UNSUPPORTED", reason: "Not supported in this market" } as const)),
    },
    {
      id: "copilot-api",
      label: "Copilot API",
      evidenceClass: "F2",
      availability: "SUPPORTED",
      reason: "Synthetic grant for this market",
    },
  ];
}

export const DEFAULT_SCOPE: Scope = {
  organizationId: "org_demo",
  brandId: "brand_example",
  market: "US",
  locale: "en-US",
  surface: "all",
  period: "28d",
};

export function scopeCatalog(scope: Pick<Scope, "organizationId" | "market">): ScopeCatalog {
  const organization = ORGANIZATIONS.find((o) => o.id === scope.organizationId) ?? ORGANIZATIONS[0];
  const market = MARKETS.find((m) => m.value === scope.market) ?? MARKETS[0];
  return {
    organizations: ORGANIZATIONS.map((o) => ({ value: o.id, label: o.label })),
    brands: organization.brands,
    markets: MARKETS.map(({ value, label, disabledReason }) => ({ value, label, disabledReason })),
    locales: market.locales,
    surfaces: surfacesFor(market.value),
    periods: [
      { value: "7d", label: "Last 7 days" },
      { value: "28d", label: "Last 28 days" },
      { value: "12w", label: "Last 12 weeks" },
    ],
  };
}

/**
 * Applies one change and drops anything that no longer fits. Changing the
 * organisation resets the whole scope, so nothing carries over from the
 * previous tenant.
 */
export function changeScope(scope: Scope, change: Partial<Scope>): Scope {
  if (change.organizationId && change.organizationId !== scope.organizationId) {
    const catalog = scopeCatalog({ organizationId: change.organizationId, market: DEFAULT_SCOPE.market });
    return { ...DEFAULT_SCOPE, organizationId: change.organizationId, brandId: catalog.brands[0].value };
  }
  const next = { ...scope, ...change };
  const catalog = scopeCatalog(next);
  if (!catalog.locales.some((l) => l.value === next.locale && !l.disabledReason)) {
    next.locale = catalog.locales.find((l) => !l.disabledReason)?.value ?? catalog.locales[0].value;
  }
  const surface = catalog.surfaces.find((s) => s.id === next.surface);
  if (surface && surface.availability !== "SUPPORTED") next.surface = "all";
  return next;
}
