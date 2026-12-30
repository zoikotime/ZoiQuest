import type { Metadata } from "next";
import { ListsView } from "@/features/search/lists-view";

export const metadata: Metadata = { title: "Keyword lists" };

export default function Page() {
  return <ListsView />;
}
