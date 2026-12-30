import type { Metadata } from "next";
import { MappingView } from "@/features/search/mapping-view";

export const metadata: Metadata = { title: "Page mapping" };

export default function Page() {
  return <MappingView />;
}
