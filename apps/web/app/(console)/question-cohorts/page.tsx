import type { Metadata } from "next";
import { ScreenView } from "@/features/screens/screen-view";
import { questionCohorts } from "@/mocks/screens";

export const metadata: Metadata = { title: "Question Cohorts" };

export default function Page() {
  return <ScreenView screen={questionCohorts} />;
}
