import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { commerceReadiness } from "@/mocks/screens";

export const metadata: Metadata = { title: "Commerce readiness" };

export default function Page() {
  return <ScreenView screen={commerceReadiness} />;
}
