import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { approvals } from "@/mocks/screens";

export const metadata: Metadata = { title: "Approvals" };

export default function Page() {
  return <ScreenView screen={approvals} />;
}
