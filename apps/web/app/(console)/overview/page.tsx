import type { Metadata } from "next";
import { ConsoleOverview } from "@/features/website/console-overview";

export const metadata: Metadata = { title: "Overview" };

export default function Page() {
  return <ConsoleOverview />;
}
