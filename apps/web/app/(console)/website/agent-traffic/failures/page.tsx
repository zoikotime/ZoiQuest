import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { retrievalFailures } from "@/mocks/screens";

export const metadata: Metadata = { title: "Retrieval failures" };

export default function Page() {
  return <ScreenView screen={retrievalFailures} />;
}
