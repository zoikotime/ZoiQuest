import type { Metadata } from "next";
import { Suspense } from "react";
import { PagesView } from "@/features/website/pages-view";

export const metadata: Metadata = { title: "Pages" };

export default async function Page({ params }: { params: Promise<{ siteId: string; crawlId: string }> }) {
  const { siteId, crawlId } = await params;
  return (
    <Suspense>
      <PagesView siteId={siteId} crawlId={crawlId} />
    </Suspense>
  );
}
