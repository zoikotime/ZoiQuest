import type { Metadata } from "next";
import { PublicView } from "@/features/website/public-view";

export const metadata: Metadata = { title: "Public analysis" };

export default function Page() {
  return <PublicView />;
}
