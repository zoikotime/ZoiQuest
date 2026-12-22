import type { Metadata } from "next";
import { StructureView } from "@/features/website/structure-view";

export const metadata: Metadata = { title: "Structure" };

export default async function Page({ params }: { params: Promise<{ siteId: string; crawlId: string }> }) {
  const { siteId, crawlId } = await params;
  return <StructureView siteId={siteId} crawlId={crawlId} />;
}
