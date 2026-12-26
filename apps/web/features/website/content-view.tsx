"use client";

import { ContentIntelligence } from "./analysis-view";
import { CrawlFrame } from "./crawl-frame";

export function ContentView({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  return (
    <CrawlFrame
      siteId={siteId}
      crawlId={crawlId}
      title="Content"
    >
      {() => <ContentIntelligence siteId={siteId} crawlId={crawlId} />}
    </CrawlFrame>
  );
}
