import { PlugZap } from "lucide-react";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { PENDING } from "@/lib/modules";
import { PageHeader } from "./page-header";

/** A page whose data source is not connected yet: what it will show and what it needs, no figures. */
export function ModulePending({ href }: { href: string }) {
  const pending = PENDING[href];
  return (
    <>
      <PageHeader title={pending.title} description={pending.shows} />
      <section aria-labelledby="pending-title" className="rounded-card border border-dashed border-line-strong bg-surface px-6 py-10 text-center">
        <PlugZap aria-hidden className="mx-auto size-8 text-ink-muted" />
        <h2 id="pending-title" className="mt-3 text-base font-semibold text-ink">
          No data yet
        </h2>
        <p className="mx-auto mt-2 max-w-xl text-[0.8125rem] text-ink-soft">{pending.needs}</p>
        <p className="mx-auto mt-1 max-w-xl text-[0.8125rem] text-ink-muted">
          Nothing is shown here until it has been measured from a connected source.
        </p>
        {pending.instead && (
          <Button asChild variant="primary" className="mt-5">
            <Link href={pending.instead.href}>{pending.instead.label}</Link>
          </Button>
        )}
      </section>
    </>
  );
}
