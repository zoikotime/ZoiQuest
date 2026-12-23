"use client";

import { ContentIntelligence } from "./analysis-view";
import { CrawlFrame } from "./crawl-frame";

export function ContentView({ siteId, crawlId }: { siteId: string; crawlId: string }) {
  return (
    <CrawlFrame
      siteId={siteId}
      crawlId={crawlId}
      title="Content intelligence"
      description="What the pages' main text is about: topics, topics without a page, titles that miss their topic, readability, and related pages to link."
    >
      {() => <ContentIntelligence siteId={siteId} crawlId={crawlId} />}
    </CrawlFrame>
  );
}
