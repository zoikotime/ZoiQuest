import { z } from "zod";

const text = z.string().min(1);

/** The brand being measured and the competitors it may be compared with. */
export const brandContextSchema = z.object({
  brand: z.object({
    id: z.string(),
    name: text,
    /** Null until the customer proves that it owns a site. */
    domain: z.string().nullable(),
    otherNames: z.array(text),
  }),
  competitors: z.array(
    z.object({
      id: z.string(),
      name: text,
      domain: text,
      /** What may be compared today, in words. */
      comparedOn: text,
    }),
  ),
  /** The rule that applies to every competitor. */
  rule: text,
});
export type BrandContext = z.infer<typeof brandContextSchema>;
