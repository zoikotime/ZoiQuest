import type { Metadata } from "next";
import { EvidenceView } from "@/features/website/evidence-view";

export const metadata: Metadata = { title: "Finding" };

export default async function Page({ params }: { params: Promise<{ siteId: string; crawlId: string; findingId: string }> }) {
  const { siteId, crawlId, findingId } = await params;
  return <EvidenceView siteId={siteId} crawlId={crawlId} id={findingId} />;
}
