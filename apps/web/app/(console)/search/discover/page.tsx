import type { Metadata } from "next";
import { DiscoverView } from "@/features/search/discover-view";

export const metadata: Metadata = { title: "Discover keywords" };

export default function Page() {
  return <DiscoverView />;
}
