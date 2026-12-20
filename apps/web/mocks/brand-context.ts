import type { BrandContext } from "@/lib/brand-context";
import type { Scope } from "@/lib/scope";

const RULE =
  "Competitors are compared only on answers to the same questions, engines and market. Their sites are not monitored, because that needs a rights review first.";

const competitor = (letter: string) => ({
  id: `cmp_${letter.toLowerCase()}`,
  name: `Competitor ${letter}`,
  domain: `competitor-${letter.toLowerCase()}.example`,
  comparedOn: "AI answers only",
});

/** Synthetic brands. The .example addresses can never belong to a real company. */
const CONTEXTS: Record<string, Record<string, BrandContext>> = {
  org_demo: {
    brand_example: {
      brand: { id: "brand_example", name: "Example Brand", domain: "brand.example", otherNames: ["ExampleBrand", "Example Co"] },
      competitors: ["A", "B", "C"].map(competitor),
      rule: RULE,
    },
    brand_example_home: {
      brand: { id: "brand_example_home", name: "Example Home", domain: null, otherNames: [] },
      competitors: [],
      rule: RULE,
    },
  },
  org_sample: {
    brand_sample: {
      brand: { id: "brand_sample", name: "Sample Brand", domain: null, otherNames: [] },
      competitors: [],
      rule: RULE,
    },
  },
};

/** Looks inside one organization only, so a brand ID from another finds nothing. */
export function brandContext({ organizationId, brandId }: Pick<Scope, "organizationId" | "brandId">): BrandContext {
  const context = CONTEXTS[organizationId]?.[brandId];
  if (!context) throw new Error("This brand is not in this organization");
  return context;
}
