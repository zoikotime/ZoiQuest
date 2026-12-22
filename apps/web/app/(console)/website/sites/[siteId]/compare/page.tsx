import type { Metadata } from "next";
import { Suspense } from "react";
import { CompareView } from "@/features/website/site-view";

export const metadata: Metadata = { title: "Compare crawls" };

export default async function Page({ params }: { params: Promise<{ siteId: string }> }) {
  const { siteId } = await params;
  return (
    <Suspense>
      <CompareView siteId={siteId} />
    </Suspense>
  );
}
