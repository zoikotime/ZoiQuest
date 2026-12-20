import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { ScreenView } from "@/features/screens/screen-view";
import { observationDetail, observations } from "@/mocks/screens";

export const metadata: Metadata = { title: "Answer & Evidence Inspector" };

const ids = Object.keys(observations.table.links ?? {});

export const generateStaticParams = () => ids.map((id) => ({ id }));

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!ids.includes(id)) notFound();
  return <ScreenView screen={observationDetail} parent reference={id} />;
}
