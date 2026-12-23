import type { Metadata } from "next";
import { ModulePending } from "@/components/shell/module-pending";

export const metadata: Metadata = { title: "Usage & credits" };

export default function Page() {
  return <ModulePending href="/account-billing/usage" />;
}
