import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { agentTraffic } from "@/mocks/screens";

export const metadata: Metadata = { title: "Agent Traffic" };

export default function Page() {
  return <ScreenView screen={agentTraffic} />;
}
