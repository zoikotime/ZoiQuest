import type { Metadata } from "next";
import { ImportView } from "@/features/search/import-view";

export const metadata: Metadata = { title: "Import data" };

export default function Page() {
  return <ImportView />;
}
