import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { observations } from "@/mocks/screens";

export const metadata: Metadata = { title: "Observations" };

export default function Page() {
  return <ScreenView screen={observations} />;
}
