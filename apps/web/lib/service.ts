import type { Scope } from "./scope";

/** An error that always carries a correlation ID the user can copy. */
export class ServiceError extends Error {
  constructor(
    message: string,
    readonly requestId: string,
  ) {
    super(message);
    this.name = "ServiceError";
  }
}

/** Lets reviewers see each page state while the app runs on synthetic data. */
export const PREVIEW_STATES = ["default", "loading", "empty", "unavailable", "error"] as const;
export type PreviewState = (typeof PREVIEW_STATES)[number];

/** Simulated network time. "Loading" never finishes, so the state can be reviewed. */
export function simulateDelay(preview: PreviewState, signal?: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    const timer = setTimeout(resolve, preview === "loading" ? 2 ** 30 : 350);
    signal?.addEventListener("abort", () => {
      clearTimeout(timer);
      reject(signal.reason);
    });
  });
}

/** The scope a reviewer's chosen state stands for. */
export function previewScope(scope: Scope, preview: PreviewState): Scope {
  if (preview === "error") throw new ServiceError("The reporting service did not respond.", "req_syn_error_504");
  if (preview === "empty") return { ...scope, organizationId: "org_sample" };
  if (preview === "unavailable") return { ...scope, organizationId: "org_demo", brandId: "brand_example_home" };
  return scope;
}
