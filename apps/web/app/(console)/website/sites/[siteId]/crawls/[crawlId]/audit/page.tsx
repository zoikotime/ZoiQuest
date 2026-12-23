import type { Metadata } from "next";
import { AuditView } from "@/features/website/audit-view";

export const metadata: Metadata = { title: "Technical audit" };

export default async function Page({ params }: { params: Promise<{ siteId: string; crawlId: string }> }) {
  const { siteId, crawlId } = await params;
  return <AuditView siteId={siteId} crawlId={crawlId} />;
}
