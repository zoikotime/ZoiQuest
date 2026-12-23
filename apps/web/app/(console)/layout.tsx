import { connection } from "next/server";
import { ConsoleProvider } from "@/components/shell/console-provider";
import { SidebarFooter, SidebarNav } from "@/components/shell/sidebar";
import { TopBar } from "@/components/shell/top-bar";
import { ApiProvider } from "@/features/website/api-context";

/** Read when each page is served, not when the console is built, so a running API can be added later. */
export default async function ConsoleLayout({ children }: { children: React.ReactNode }) {
  await connection();
  return (
    <ConsoleProvider>
      <ApiProvider configured={Boolean(process.env.ZQ_DEV_IDENTITY)}>
        <a
          href="#content"
          className="fixed start-3 top-2 z-70 -translate-y-20 rounded-md bg-surface px-4 py-2 font-medium text-ink shadow-float focus:translate-y-0"
        >
          Skip to content
        </a>
        <TopBar />
        <div className="flex">
          <aside className="sticky top-14 hidden h-[calc(100dvh-3.5rem)] shrink-0 flex-col justify-between overflow-y-auto border-e border-line bg-rail md:flex xl:w-60">
            <div className="xl:hidden">
              <SidebarNav compact />
            </div>
            <div className="hidden xl:block">
              <SidebarNav />
            </div>
            <div className="hidden xl:block">
              <SidebarFooter />
            </div>
          </aside>
          <div className="min-w-0 flex-1">
            <main id="content" tabIndex={-1} className="mx-auto max-w-[100rem] space-y-6 px-4 py-6 outline-none md:px-6 xl:px-8">
              {children}
            </main>
          </div>
        </div>
      </ApiProvider>
    </ConsoleProvider>
  );
}
