import { connection } from "next/server";
import type { ReactNode } from "react";
import { ApiProvider } from "@/features/website/api-context";

/** Read when each page is served, not when the console is built, so a running API can be added later. */
export default async function WebsiteLayout({ children }: { children: ReactNode }) {
  await connection();
  return <ApiProvider configured={Boolean(process.env.ZQ_DEV_IDENTITY)}>{children}</ApiProvider>;
}
