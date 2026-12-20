import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { connectionsRights } from "@/mocks/screens";

export const metadata: Metadata = { title: "Connections & Rights" };

export default function Page() {
  return <ScreenView screen={connectionsRights} />;
}
