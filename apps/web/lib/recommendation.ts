import { z } from "zod";
import { EVIDENCE_CLASSES } from "./status";
import { WORKSPACE_IDS } from "./workspaces";

export const RECOMMENDATION_TYPES = ["AI visibility", "Website", "Search content", "Links", "Commerce"] as const;

const band = z.enum(["High", "Medium", "Low"]);

/**
 * One recommendation from the shared Content Optimization engine.
 * Every ranking input is sent, so the order can always be explained.
 */
export const recommendationSchema = z.object({
  id: z.string(),
  finding: z.string(),
  area: z.enum(WORKSPACE_IDS),
  type: z.enum(RECOMMENDATION_TYPES),
  observed: z.string(),
  alternative: z.string(),
  counterEvidence: z.string(),
  /** Opens in the Evidence Inspector. A recommendation always has at least one. */
  evidenceIds: z.array(z.string()).min(1),
  evidenceCount: z.number().int().positive(),
  evidenceUnit: z.string(),
  evidenceSource: z.string(),
  evidenceClass: z.enum(EVIDENCE_CLASSES).nullable(),
  caveat: z.string(),
  route: z.enum(["A1", "A2", "INVESTIGATE"]),
  state: z.string(),
  priority: z.object({
    evidence: z.enum(["Reviewed", "Mixed", "Low"]),
    /** Null when the impact cannot be estimated. It is never guessed. */
    impact: band.nullable(),
    impactBasis: z.string(),
    urgency: band,
    effort: band,
    dependsOn: z.string(),
  }),
});
export type Recommendation = z.infer<typeof recommendationSchema>;
