import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { usage } from "@/mocks/screens";

export const metadata: Metadata = { title: "Usage & credits" };

export default function Page() {
  return <ScreenView screen={usage} />;
}
