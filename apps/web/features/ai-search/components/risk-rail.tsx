import { AlertTriangle, Ban, ChevronRight, Info } from "lucide-react";
import Link from "next/link";
import { Card, CardHeader } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import type { RailItem } from "../schema";

const TONE = {
  critical: { icon: Ban, className: "bg-rose-wash text-rose-deep", label: "Blocked" },
  caution: { icon: AlertTriangle, className: "bg-amber-wash text-amber-deep", label: "Caution" },
  info: { icon: Info, className: "bg-cobalt-wash text-cobalt-deep", label: "Information" },
};

export function RiskRail({ items }: { items: RailItem[] }) {
  return (
    <Card className="flex flex-col">
      <CardHeader title="Evidence and risk" description="What limits the results on this page" />
      <ul className="flex-1 divide-y divide-line border-t border-line">
        {items.map((item) => {
          const { icon: Icon, className, label } = TONE[item.tone];
          return (
            <li key={item.id}>
              <Link href={item.href} className="group flex gap-3 px-5 py-3 hover:bg-sunken">
                <span className={cn("mt-0.5 flex size-6 shrink-0 items-center justify-center rounded", className)}>
                  <Icon className="size-3.5" aria-hidden />
                  <span className="sr-only">{label}</span>
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block font-medium">{item.title}</span>
                  <span className="block text-[0.8125rem] text-ink-soft">{item.detail}</span>
                  <span className="sr-only">{item.action}</span>
                </span>
                <ChevronRight className="mt-1 size-4 shrink-0 text-ink-muted group-hover:text-cobalt-deep rtl:rotate-180" aria-hidden />
              </Link>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}
