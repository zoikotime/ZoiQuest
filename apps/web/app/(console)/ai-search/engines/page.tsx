import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { discovery } from "@/mocks/screens";

export const metadata: Metadata = { title: "Engine comparison" };

export default function Page() {
  return <ScreenView screen={discovery} />;
}
