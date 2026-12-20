import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { entitlements } from "@/mocks/screens";

export const metadata: Metadata = { title: "Entitlements" };

export default function Page() {
  return <ScreenView screen={entitlements} />;
}
