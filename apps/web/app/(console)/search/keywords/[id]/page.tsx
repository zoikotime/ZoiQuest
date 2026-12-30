import type { Metadata } from "next";
import { KeywordView } from "@/features/search/keyword-view";

export const metadata: Metadata = { title: "Keyword" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <KeywordView id={id} />;
}
