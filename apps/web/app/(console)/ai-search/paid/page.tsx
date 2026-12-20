import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { paidOrganic } from "@/mocks/screens";

export const metadata: Metadata = { title: "Shopping & paid" };

export default function Page() {
  return <ScreenView screen={paidOrganic} />;
}
