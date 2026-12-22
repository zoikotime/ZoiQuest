import type { Metadata } from "next";
import { OverviewView } from "@/features/website/overview-view";

export const metadata: Metadata = { title: "Website Intelligence" };

export default function Page() {
  return <OverviewView />;
}
