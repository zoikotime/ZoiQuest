import type { Metadata } from "next";
import { ModulePending } from "@/components/shell/module-pending";

export const metadata: Metadata = { title: "Entitlements" };

export default function Page() {
  return <ModulePending href="/account-billing/entitlements" />;
}
