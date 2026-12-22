import type { Metadata } from "next";
import { Suspense } from "react";
import { IssuesView } from "@/features/website/issues-view";

export const metadata: Metadata = { title: "Issues & recommendations" };

export default async function Page({ params }: { params: Promise<{ siteId: string; crawlId: string }> }) {
  const { siteId, crawlId } = await params;
  return (
    <Suspense>
      <IssuesView siteId={siteId} crawlId={crawlId} />
    </Suspense>
  );
}
