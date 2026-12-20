import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { plans } from "@/mocks/screens";

export const metadata: Metadata = { title: "Account & Billing" };

export default function Page() {
  return <ScreenView screen={plans} />;
}
