import type { Metadata } from "next";
import { ClustersView } from "@/features/search/clusters-view";

export const metadata: Metadata = { title: "Keyword groups" };

export default function Page() {
  return <ClustersView />;
}
