import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { opportunities } from "@/mocks/screens";

export const metadata: Metadata = { title: "Opportunities" };

export default function Page() {
  return <ScreenView screen={opportunities} />;
}
