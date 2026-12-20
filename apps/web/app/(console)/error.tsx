"use client";

import { ErrorState } from "@/components/evidence/states";

export default function ConsoleError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return <ErrorState message="Something went wrong while showing this page." requestId={error.digest} onRetry={reset} />;
}
