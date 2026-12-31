import type { Metadata } from "next";
import { OverviewView } from "@/features/search/overview-view";

export const metadata: Metadata = { title: "Search overview" };

export default function Page() {
  return <OverviewView />;
}
