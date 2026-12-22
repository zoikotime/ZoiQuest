import type { Metadata } from "next";
import { SitesView } from "@/features/website/overview-view";

export const metadata: Metadata = { title: "Websites" };

export default function Page() {
  return <SitesView />;
}
