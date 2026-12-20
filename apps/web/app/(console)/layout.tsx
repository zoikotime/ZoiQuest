import { Suspense } from "react";
import { ConsoleProvider } from "@/components/shell/console-provider";
import { ScopeBar } from "@/components/shell/scope-bar";
import { SidebarFooter, SidebarNav } from "@/components/shell/sidebar";
import { TopBar } from "@/components/shell/top-bar";
import { EvidenceInspector } from "@/features/evidence/evidence-inspector";

export default function ConsoleLayout({ children }: { children: React.ReactNode }) {
  return (
    <ConsoleProvider>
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
          <ScopeBar />
          <main id="content" tabIndex={-1} className="mx-auto max-w-[100rem] space-y-6 px-4 py-6 outline-none md:px-6 xl:px-8">
            {children}
          </main>
        </div>
      </div>
      <Suspense>
        <EvidenceInspector />
      </Suspense>
    </ConsoleProvider>
  );
}
