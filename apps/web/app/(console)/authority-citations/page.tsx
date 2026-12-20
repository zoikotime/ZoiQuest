import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { authorityGraph } from "@/mocks/screens";

export const metadata: Metadata = { title: "Authority & Citations" };

export default function Page() {
  return <ScreenView screen={authorityGraph} />;
}
