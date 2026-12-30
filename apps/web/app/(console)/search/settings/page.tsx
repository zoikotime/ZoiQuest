import type { Metadata } from "next";
import { SettingsView } from "@/features/search/settings-view";

export const metadata: Metadata = { title: "Settings" };

export default function Page() {
  return <SettingsView />;
}
