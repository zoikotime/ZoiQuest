import type { Metadata } from "next";
import { SiteView } from "@/features/website/site-view";

export const metadata: Metadata = { title: "Website" };

/** Whether the site exists, and may be seen, is decided by the API. */
export default async function Page({ params }: { params: Promise<{ siteId: string }> }) {
  const { siteId } = await params;
  return <SiteView siteId={siteId} />;
}
