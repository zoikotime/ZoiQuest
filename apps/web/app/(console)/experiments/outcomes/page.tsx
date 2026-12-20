import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { outcomeLedger } from "@/mocks/screens";

export const metadata: Metadata = { title: "Outcome ledger" };

export default function Page() {
  return <ScreenView screen={outcomeLedger} />;
}
