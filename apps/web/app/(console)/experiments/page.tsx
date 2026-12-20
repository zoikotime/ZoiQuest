import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { experimentDesign } from "@/mocks/screens";

export const metadata: Metadata = { title: "Experiments" };

export default function Page() {
  return <ScreenView screen={experimentDesign} />;
}
