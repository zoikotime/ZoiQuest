import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { deployments } from "@/mocks/screens";

export const metadata: Metadata = { title: "Deployment History" };

export default function Page() {
  return <ScreenView screen={deployments} />;
}
