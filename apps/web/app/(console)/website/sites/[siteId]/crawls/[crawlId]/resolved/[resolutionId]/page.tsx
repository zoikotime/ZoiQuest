import type { Metadata } from "next";
import { EvidenceView } from "@/features/website/evidence-view";

export const metadata: Metadata = { title: "Finding that is gone" };

export default async function Page({ params }: { params: Promise<{ siteId: string; crawlId: string; resolutionId: string }> }) {
  const { siteId, crawlId, resolutionId } = await params;
  return <EvidenceView siteId={siteId} crawlId={crawlId} id={resolutionId} gone />;
}
