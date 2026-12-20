import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { missions } from "@/mocks/screens";

export const metadata: Metadata = { title: "AI Missions" };

export default function Page() {
  return <ScreenView screen={missions} />;
}
