import type { Metadata } from "next";
import { PageHeader } from "@/components/shell/page-header";
import { ProjectProvider } from "@/features/search/frame";
import { SearchArea } from "@/features/search/overview-area";
import { WebsiteArea } from "@/features/website/console-overview";

export const metadata: Metadata = { title: "Overview" };

/** Each area reads its own data, so one that is slow or fails leaves the other as it is. */
export default function Page() {
  return (
    <>
      <PageHeader title="Overview" description="How your websites and your searches are doing, and what to do next." />
      <div className="grid items-start gap-x-6 gap-y-10 xl:grid-cols-2">
        <WebsiteArea />
        <ProjectProvider>
          <SearchArea />
        </ProjectProvider>
      </div>
    </>
  );
}
