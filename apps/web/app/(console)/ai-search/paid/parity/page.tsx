import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { feedParity } from "@/mocks/screens";

export const metadata: Metadata = { title: "Feed & checkout parity" };

export default function Page() {
  return <ScreenView screen={feedParity} />;
}
