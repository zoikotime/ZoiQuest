import Link from "next/link";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { PENDING } from "@/lib/modules";
import { PageHeader } from "./page-header";

/**
 * A planned capability's page: what it will provide and what it needs before it can. It has no
 * figures, charts or sample results, so nothing unfinished looks as if it works.
 */
export function CapabilityPreview({ href }: { href: string }) {
  const capability = PENDING[href];
  return (
    <>
      <PageHeader title={capability.title} description={capability.shows} status={<Badge tone="info">Coming soon</Badge>} />
      <Card>
        <div className="p-5">
          <h2 className="text-base font-semibold text-ink">What it will provide</h2>
          <ul className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {capability.features?.map((feature) => (
              <li key={feature.title} className="rounded-md border border-dashed border-line-strong px-4 py-3">
                <h3 className="font-medium text-ink">{feature.title}</h3>
                <p className="mt-1 text-[0.8125rem] text-ink-soft">{feature.text}</p>
              </li>
            ))}
          </ul>
        </div>
        <div className="border-t border-line px-5 py-4">
          <h2 className="text-sm font-semibold text-ink">Not yet available</h2>
          <p className="mt-1 max-w-[70ch] text-[0.8125rem] text-ink-soft">{capability.needs}</p>
          {capability.instead && (
            <Button asChild variant="secondary" className="mt-3">
              <Link href={capability.instead.href}>{capability.instead.label}</Link>
            </Button>
          )}
        </div>
      </Card>
    </>
  );
}
