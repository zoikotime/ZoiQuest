import type { ReactNode } from "react";
import { ProjectProvider } from "@/features/search/frame";

/**
 * The research project in use, shared by every Search page.
 *
 * The console's layout is served on each request, so the pages below need no Suspense boundary to read
 * the address bar, and must not have one: this layout would then go live first, and its data could arrive
 * while the page still matched the server's HTML against its own first render (React error 418).
 */
export default function SearchLayout({ children }: { children: ReactNode }) {
  return <ProjectProvider>{children}</ProjectProvider>;
}
