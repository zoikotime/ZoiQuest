import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { reports } from "@/mocks/screens";

export const metadata: Metadata = { title: "Reports" };

export default function Page() {
  return <ScreenView screen={reports} />;
}
