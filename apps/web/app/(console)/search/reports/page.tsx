import type { Metadata } from "next";
import { ReportsView } from "@/features/search/reports-view";

export const metadata: Metadata = { title: "Reports and exports" };

export default function Page() {
  return <ReportsView />;
}
