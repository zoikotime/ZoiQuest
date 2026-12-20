import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { missionSpend } from "@/mocks/screens";

export const metadata: Metadata = { title: "Spend controls" };

export default function Page() {
  return <ScreenView screen={missionSpend} />;
}
