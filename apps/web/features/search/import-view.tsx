"use client";

import { useQuery } from "@tanstack/react-query";
import { CircleCheck, Download, FileUp, Square } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useOrganization } from "@/features/website/hooks";
import { ActionResult, inputClass } from "@/features/website/ui";
import { countryName } from "@/lib/countries";
import { formatCount, formatDateTime, formatNumber } from "@/lib/format";
import {
  IMPORT_FIELD_LABEL,
  IMPORT_KINDS,
  METRIC_LABEL,
  download,
  importKind,
  inBackground,
  isChecking,
  uploadImport,
  type Cell,
  type CheckUnderWay,
  type ImportCheck,
  type ImportKind,
  type ImportRun,
  type InvalidRow,
  type SearchSettings,
} from "@/lib/search";
import { cn } from "@/lib/utils";
import { waitingText } from "@/lib/waiting";
import { api } from "@/lib/website";
import { SearchFrame } from "./frame";
import { useAddress, useProject, useProjectPath, useProjectQuery, useSearchAction, useSearchQuery } from "./hooks";
import { ImportList } from "./import-list";
import { ListChoice, useListChoice } from "./list-choice";
import { Check, Choice, CountryChoice, Details, Field, LANGUAGES, Notice, SearchView, TABLE, TextInput } from "./ui";

const PERFORMANCE = ["clicks", "impressions", "ctr", "position"];
/** What a column can hold, grouped by the kind of file it is usual in. */
const FIELD_GROUPS = [
  { label: "Keywords", fields: ["keyword", "search_volume", "keyword_difficulty", "cpc", "competition", "intent"] },
  { label: "Search performance", fields: ["clicks", "impressions", "ctr", "position", "page"] },
  { label: "About the row", fields: ["date", "country", "language", "source"] },
];
const KINDS = Object.keys(IMPORT_KINDS) as ImportKind[];

function cellText(cell: Cell): string {
  if (cell === null || cell === undefined) return "";
  if (typeof cell === "object") {
    if ("formula" in cell) return `Formula, not calculated: ${cell.formula}`;
    if ("error" in cell) return `Spreadsheet error ${cell.error}`;
    return `Too long (${formatNumber(cell.tooLong)} characters)`;
  }
  return String(cell);
}

const columnName = (name: string, index: number) => name || `Column ${index + 1}`;

/** Adds keywords or search performance from a file: choose it, match its columns, see what will be saved, import. */
export function ImportView() {
  const address = useAddress();
  const importId = address.get("import") || null;
  const kind: ImportKind = address.get("kind") === "performance" ? "performance" : "keywords";
  const imports = useProjectQuery<{ items: ImportRun[] }>("/imports", (data) => data.items.some(inBackground));
  const [discarded, setDiscarded] = useState<string | null>(null);
  const open = (id: string | null) => {
    address.set({ import: id });
    setDiscarded(null);
  };
  return (
    <SearchFrame title="Import data" description="Add keywords or search results from a spreadsheet. Nothing is saved until you have checked it.">
      {discarded && <ActionResult error={null} success={`${discarded} was discarded. Nothing from it was saved.`} />}
      {importId ? (
        <OpenImport
          key={importId}
          importId={importId}
          chosen={kind}
          onClose={() => open(null)}
          onDiscarded={(name) => {
            open(null);
            setDiscarded(name);
          }}
        />
      ) : (
        <ChooseFile
          kind={kind}
          onKind={(next) => address.set({ kind: next === "keywords" ? null : next })}
          onUploaded={(id) => {
            open(id);
            void imports.refetch();
          }}
          onRefused={() => void imports.refetch()}
        />
      )}
      <SearchView query={imports} label="your imports">
        {(data) => <ImportList few imports={data.items} current={importId} onOpen={open} />}
      </SearchView>
    </SearchFrame>
  );
}

const STEPS = ["Choose a file", "Check it", "Done"];

/** Where the person is in the import. */
function Steps({ current }: { current: number }) {
  return (
    <ol className="flex flex-wrap items-center gap-x-5 gap-y-2 text-[0.8125rem]" aria-label="Steps of the import">
      {STEPS.map((step, i) => (
        <li key={step} aria-current={i === current ? "step" : undefined} className={cn("inline-flex items-center gap-2", i === current ? "font-medium text-ink" : "text-ink-muted")}>
          <span
            aria-hidden
            className={cn(
              "flex size-5 items-center justify-center rounded-full text-xs font-semibold",
              i === current ? "bg-cobalt text-white" : i < current ? "bg-cobalt-wash text-cobalt-deep" : "bg-sunken text-ink-soft",
            )}
          >
            {i + 1}
          </span>
          {step}
        </li>
      ))}
    </ol>
  );
}

// Step 1 -------------------------------------------------------------------------------------------

function ChooseFile({
  kind,
  onKind,
  onUploaded,
  onRefused,
}: {
  kind: ImportKind;
  onKind: (kind: ImportKind) => void;
  onUploaded: (importId: string) => void;
  onRefused: () => void;
}) {
  const { organization } = useOrganization();
  const { project } = useProject();
  const settings = useSearchQuery<SearchSettings>("/settings");
  const [sending, setSending] = useState<string | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [over, setOver] = useState(false);
  const limits = settings.data?.imports;
  const { example } = IMPORT_KINDS[kind];

  const send = async (file: File | undefined) => {
    if (!file || !organization || !project || sending) return;
    setSending(file.name);
    setError(null);
    try {
      onUploaded((await uploadImport(organization.id, project.id, file)).id);
    } catch (problem) {
      setError(problem as Error);
      onRefused();
    } finally {
      setSending(null);
    }
  };
  const template = (format: "csv" | "xlsx") => {
    setError(null);
    if (organization) download(`/orgs/${organization.id}/search/import-template?format=${format}&kind=${kind}`, `zoiquest-${kind}-template.${format}`).catch(setError);
  };

  return (
    <Card>
      <div className="px-5 pt-4"><Steps current={0} /></div>
      <div className="space-y-6 px-5 py-5">
        <fieldset>
          <legend className="mb-2 font-medium text-ink">What is in your file?</legend>
          <div className="grid gap-3 md:grid-cols-2">
            {KINDS.map((option) => (
              <label
                key={option}
                className="flex cursor-pointer items-start gap-3 rounded-card border border-line-strong p-4 hover:bg-sunken has-checked:border-cobalt has-checked:bg-cobalt-wash has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-cobalt"
              >
                <input type="radio" name="import-kind" value={option} checked={option === kind} onChange={() => onKind(option)} className="mt-0.5 size-4 shrink-0 accent-cobalt outline-none" />
                <span className="text-[0.8125rem]">
                  <span className="block text-sm font-medium text-ink">{IMPORT_KINDS[option].label}</span>
                  <span className="mt-0.5 block text-ink-soft">{IMPORT_KINDS[option].text}</span>
                  <span className="mt-1 block text-xs text-ink-muted">{IMPORT_KINDS[option].from}</span>
                </span>
              </label>
            ))}
          </div>
        </fieldset>

        <section aria-labelledby="example-heading">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <h2 id="example-heading" className="font-medium text-ink">What it should look like</h2>
            <span className="flex flex-wrap items-center gap-2 text-[0.8125rem] text-ink-soft">
              Empty template:
              {(["csv", "xlsx"] as const).map((format) => (
                <Button key={format} size="sm" onClick={() => template(format)} aria-label={`Download the ${format === "csv" ? "CSV" : "Excel"} template`}>
                  <Download aria-hidden /> {format === "csv" ? "CSV" : "Excel"}
                </Button>
              ))}
            </span>
          </div>
          <div className="relative overflow-x-auto rounded-md border border-line" tabIndex={0} role="region" aria-label="Example file">
            <table className={TABLE.table}>
              <thead className={TABLE.head}>
                <tr>{example.columns.map((column) => <th key={column} scope="col" className={cn(TABLE.th, "font-mono text-xs first:ps-3 last:pe-3")}>{column}</th>)}</tr>
              </thead>
              <tbody>
                {example.rows.map((row) => (
                  <tr key={row[0]} className="border-t border-line text-ink-soft">
                    {row.map((cell, i) => <td key={i} className="px-2.5 py-2 whitespace-nowrap first:ps-3 last:pe-3">{cell}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-[0.8125rem] text-ink-soft">
            {kind === "keywords"
              ? "Only the keyword column is needed. Empty cells are fine: they show as not available."
              : "Each row is one search, with at least one figure. If your file has no date column, you enter the days it covers in the next step."}{" "}
            Your columns can have other names and any order, as you match them in the next step.
          </p>
        </section>

        <div className="space-y-2">
          <label
            onDragOver={(event) => {
              event.preventDefault();
              setOver(true);
            }}
            onDragLeave={() => setOver(false)}
            onDrop={(event) => {
              event.preventDefault();
              setOver(false);
              void send(event.dataTransfer.files[0]);
            }}
            className={cn(
              "flex cursor-pointer flex-col items-center gap-1 rounded-card border border-dashed px-6 py-8 text-center has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-cobalt",
              over ? "border-cobalt bg-cobalt-wash" : "border-line-strong bg-sunken hover:border-cobalt",
            )}
          >
            <FileUp className="size-6 text-cobalt" aria-hidden />
            <span className="font-medium text-ink">Choose a CSV or Excel file</span>
            <span className="text-[0.8125rem] text-ink-soft">
              or drop it here{limits && `. Up to ${formatNumber(Math.round(limits.maxBytes / (1024 * 1024)))} MB and ${formatNumber(limits.maxRows)} rows`}
            </span>
            <input
              type="file"
              className="sr-only"
              accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              disabled={sending !== null || !project}
              onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = "";
                void send(file);
              }}
            />
          </label>
          <p role="status" className="text-[0.8125rem] text-ink-soft">{sending && `Reading ${sending}…`}</p>
          <ActionResult error={error} />
          {limits && (
            <Details summary="More about files">
              <ul className="list-disc space-y-1 ps-5 text-ink-soft">
                <li>At most {formatNumber(limits.maxColumns)} columns. An Excel file may have {formatNumber(limits.xlsxMaxCells)} filled cells; for more, save it as CSV.</li>
                <li>Formulas are never calculated: save their results as values first. Files with macros or a password are refused.</li>
                <li>An uploaded file waits {formatNumber(limits.stagedHours)} hours for you to import it, then it is removed.</li>
                <li>Large Excel files, and files of more than {formatNumber(limits.inlineMaxRows)} rows, are read, checked and imported in the background, so you can go on working.</li>
              </ul>
            </Details>
          )}
        </div>
      </div>
    </Card>
  );
}

// Step 2 -------------------------------------------------------------------------------------------

function OpenImport({ importId, chosen, onClose, onDiscarded }: { importId: string; chosen: ImportKind; onClose: () => void; onDiscarded: (fileName: string) => void }) {
  // While the worker reads or imports the file, the page asks for its state every few seconds.
  const run = useProjectQuery<ImportRun>(`/imports/${importId}`, inBackground);
  return (
    <SearchView
      query={run}
      label="your file"
      missing={(error) => (error.status === 404 ? { title: "This import is not in the project", reason: "Choose another project at the top of the page, or pick an import from the list below." } : null)}
    >
      {(data) =>
        data.status === "staged" ? (
          <CheckFile data={data} chosen={chosen} onDiscarded={() => onDiscarded(data.fileName)} />
        ) : inBackground(data) ? (
          <Underway data={data} onClose={onClose} onDiscarded={() => onDiscarded(data.fileName)} />
        ) : (
          <Finished data={data} onClose={onClose} />
        )
      }
    </SearchView>
  );
}

function CheckFile({ data, chosen, onDiscarded }: { data: ImportRun; chosen: ImportKind; onDiscarded: () => void }) {
  const { organization } = useOrganization();
  const { project } = useProject();
  const path = useProjectPath();
  const settings = useSearchQuery<SearchSettings>("/settings");
  const list = useListChoice();
  const commit = useSearchAction<ImportRun>();
  const cancel = useSearchAction<ImportRun>();
  // A file back from a failed import starts from the choices made for it then.
  const [mapping, setMapping] = useState<Record<string, number>>(data.columnMapping ?? data.suggestedMapping);
  const [source, setSource] = useState(data.declaredSource ?? "");
  const [periodStart, setPeriodStart] = useState(data.periodStart ?? "");
  const [periodEnd, setPeriodEnd] = useState(data.periodEnd ?? "");
  const [country, setCountry] = useState("");
  const [language, setLanguage] = useState(project?.language ?? "en");
  const [again, setAgain] = useState(false);

  const kind = importKind(mapping);
  const fields = settings.data?.imports.fields ?? [];
  const needsPeriod = PERFORMANCE.some((figure) => figure in mapping) && !("date" in mapping);
  const complete = kind !== null && (!needsPeriod || (periodStart !== "" && periodEnd !== ""));
  // What decides which rows can be read. The source's name and the list do not.
  const choices = {
    columnMapping: mapping,
    periodStart: periodStart || null,
    periodEnd: periodEnd || null,
    defaultCountry: country || null,
    defaultLanguage: language,
  };
  // The check writes nothing. The first one runs by itself; after a change, only when asked for, and a
  // file can be imported only with the choices that were checked.
  const [asked, setAsked] = useState(complete ? choices : null);
  const check = useQuery<ImportCheck | CheckUnderWay, Error>({
    queryKey: ["search-import-check", organization?.id, project?.id, data.id, asked],
    queryFn: () => api.post<ImportCheck | CheckUnderWay>(`/orgs/${organization!.id}/search/projects/${project!.id}/imports/${data.id}/validate`, asked),
    enabled: asked !== null && Boolean(organization && project),
    retry: false,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    // The worker checks a large file: the same request asked again gives its result.
    refetchInterval: (query) => (isChecking(query.state.data) && !query.state.error ? 2000 : false),
  });
  const fresh = asked !== null && JSON.stringify(asked) === JSON.stringify(choices);
  const checked = fresh && check.data && !isChecking(check.data) ? check.data : undefined;
  const checking = check.isFetching || (fresh && !check.error && isChecking(check.data));
  const same = data.sameFile?.[0];
  const left = data.header.map((name, i) => ({ name: columnName(name, i), i })).filter(({ i }) => !Object.values(mapping).includes(i));

  const fieldOf = (column: number) => Object.entries(mapping).find(([, c]) => c === column)?.[0] ?? "";
  const setColumn = (column: number, field: string) =>
    setMapping((current) => {
      const next = Object.fromEntries(Object.entries(current).filter(([f, c]) => c !== column && f !== field));
      if (field) next[field] = column;
      return next;
    });
  const save = async () => {
    let listId: string | null;
    try {
      listId = await list.resolve();
    } catch {
      return; // The list choice shows why.
    }
    commit.mutate({ path: path(`/imports/${data.id}/commit`), body: { ...choices, declaredSource: source.trim() || null, listId } });
  };

  return (
    <Card>
      <div className="px-5 pt-4"><Steps current={1} /></div>
      <div className="flex flex-wrap items-start justify-between gap-3 px-5 pt-5">
        <div className="min-w-0">
          <h2 className="text-lg font-semibold break-all text-ink">{data.fileName}</h2>
          <p className="text-[0.8125rem] text-ink-soft">
            {data.rowCount === null ? "Rows not counted yet" : formatCount(data.rowCount, "rows")}
            {data.sheetName && ` on the sheet “${data.sheetName}”`}
            {kind && `, read as ${kind === "both" ? "keywords and search performance" : IMPORT_KINDS[kind].label.toLowerCase()}`}
          </p>
        </div>
        <Button size="sm" disabled={cancel.isPending} onClick={() => cancel.mutate({ path: path(`/imports/${data.id}/cancel`) }, { onSuccess: onDiscarded })}>
          Discard this file
        </Button>
      </div>
      <div className="space-y-6 px-5 py-5 text-[0.8125rem]">
        {data.error && <Notice tone="caution">The last import of this file did not finish: {data.error} Nothing from it was saved.</Notice>}
        {same && (
          <Notice tone="caution">
            <p>
              <strong className="font-medium">You already imported this file</strong>
              {same.committedAt && ` on ${formatDateTime(same.committedAt)}`}
              {same.fileName !== data.fileName && `, as “${same.fileName}”`}. Importing it again stores its figures a second time.
            </p>
            <div className="mt-1.5"><Check label="Import it again anyway" checked={again} onChange={setAgain} /></div>
          </Notice>
        )}
        {kind && kind !== "both" && kind !== chosen && (
          <Notice>
            This looks like a {IMPORT_KINDS[kind].label.toLowerCase()} file, so it is imported as one. Change what a column holds below if that is wrong.
          </Notice>
        )}
        {(data.warnings ?? []).map((warning) => <Notice key={warning} tone="caution">{warning}</Notice>)}

        <section aria-labelledby="columns-heading">
          <h3 id="columns-heading" className="text-sm font-medium text-ink">Match your columns</h3>
          <p className="mb-2 text-ink-soft">ZoiQuest matched the names it knows. Check that each column is imported as the right thing.</p>
          <div className="relative overflow-x-auto rounded-md border border-line" role="region" aria-label="Columns of the file" tabIndex={0}>
            <table className={TABLE.table}>
              <thead className={TABLE.head}>
                <tr>
                  <th scope="col" className={TABLE.th}>Column in your file</th>
                  <th scope="col" className={cn(TABLE.th, "max-sm:hidden")}>First values</th>
                  <th scope="col" className={TABLE.th}>Import as</th>
                </tr>
              </thead>
              <tbody>
                {data.header.map((name, column) => {
                  const field = fieldOf(column);
                  const values = (data.sample ?? []).slice(0, 3).map((row) => cellText(row[column] ?? null)).filter(Boolean);
                  return (
                    <tr key={column} className="border-t border-line align-top">
                      <th scope="row" className={cn(TABLE.td, TABLE.name, "font-medium wrap-anywhere", !field && "text-ink-muted")}>
                        {columnName(name, column)}
                        <span className="mt-0.5 line-clamp-2 text-xs font-normal text-ink-muted sm:hidden">{values.join(" · ")}</span>
                      </th>
                      <td className={cn(TABLE.td, "text-ink-soft max-sm:hidden")}>
                        {values.map((value, i) => <span key={i} className="block max-w-64 truncate">{value}</span>)}
                      </td>
                      <td className={TABLE.td}>
                        <select
                          aria-label={`Import ${columnName(name, column)} as`}
                          value={field}
                          onChange={(event) => setColumn(column, event.target.value)}
                          className={cn(inputClass, "pe-8 max-sm:w-40 max-sm:ps-2 max-sm:pe-1 sm:w-52", !field && "text-ink-muted")}
                        >
                          <option value="">Do not import</option>
                          {FIELD_GROUPS.map((group) => (
                            <optgroup key={group.label} label={group.label}>
                              {group.fields.map((f) => <option key={f} value={f}>{IMPORT_FIELD_LABEL[f] ?? f}</option>)}
                            </optgroup>
                          ))}
                        </select>
                        {field && <span className="mt-1 block max-w-72 text-xs text-ink-muted">{fields.find((f) => f.field === field)?.accepts}</span>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-ink-soft">
            {left.length === 0 ? "Every column is imported." : `Not imported: ${left.map(({ name }) => name).join(", ")}.`}
          </p>
          {kind === null && <Notice tone="caution" className="mt-2">Choose which column holds the keywords, or the searches, to go on.</Notice>}
        </section>

        <section aria-labelledby="about-heading" className="space-y-4">
          <h3 id="about-heading" className="text-sm font-medium text-ink">About this file</h3>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            <Field label="Which tool or report is it from? (optional)" hint="Shown with every figure of this file, so you can tell where it came from.">
              <TextInput value={source} onChange={setSource} maxLength={120} placeholder={kind === "performance" ? "Search Console export" : "Google Ads Keyword Planner"} />
            </Field>
            {needsPeriod && (
              <>
                <Field label="First day the figures cover" hint="Needed, as the file has no date column.">
                  <TextInput type="date" required value={periodStart} onChange={setPeriodStart} max={periodEnd || undefined} />
                </Field>
                <Field label="Last day the figures cover">
                  <TextInput type="date" required value={periodEnd} onChange={setPeriodEnd} min={periodStart || undefined} />
                </Field>
              </>
            )}
          </div>
          <ListChoice choice={list} label="Also add the keywords to a list" />
          <Details summary="Country and language of rows without one">
            <div className="grid gap-4 rounded-md border border-line p-4 md:grid-cols-2">
              <Field label="Country" hint={project?.country ? `Without a choice, the project's country is used: ${countryName(project.country)}.` : undefined}>
                <CountryChoice value={country} onChange={setCountry} />
              </Field>
              <Field label="Language">
                <Choice value={language} onChange={setLanguage} options={LANGUAGES} />
              </Field>
            </div>
          </Details>
        </section>

        <section aria-labelledby="check-heading" aria-live="polite" className="space-y-3">
          <h3 id="check-heading" className="text-sm font-medium text-ink">What will be imported</h3>
          {checking ? (
            <p role="status" className="text-ink-soft">
              Checking {formatCount(data.rowCount ?? 0, "rows")}… {isChecking(check.data) && waitingText("search", check.data.run)}
            </p>
          ) : checked ? (
            <CheckResult check={checked} />
          ) : fresh && check.error ? null : (
            <p className="text-ink-soft">
              {!complete
                ? kind === null
                  ? "Match the keyword column first."
                  : "Enter the days the figures cover first."
                : asked
                  ? "You changed something, so check the file again to see what will be saved."
                  : "Check the file to see what will be saved."}
            </p>
          )}
          <ActionResult error={(fresh ? check.error : null) ?? list.error ?? commit.error ?? cancel.error} />
          <div className="flex flex-wrap items-center gap-2">
            {!checked && (
              <Button variant="primary" disabled={!complete || checking} onClick={() => (fresh ? void check.refetch() : setAsked(choices))}>
                {checking ? "Checking…" : asked ? "Check again" : "Check the file"}
              </Button>
            )}
            {checked && (
              <Button
                variant="primary"
                disabled={checked.validRows === 0 || !list.ready || list.pending || commit.isPending || (Boolean(same) && !again)}
                onClick={() => void save()}
              >
                {commit.isPending || list.pending ? "Importing…" : `Import ${formatCount(checked.validRows, "rows")}`}
              </Button>
            )}
            {checked && same && !again && <span className="text-ink-soft">Tick “Import it again anyway” above first.</span>}
            {checked && settings.data && (data.rowCount ?? 0) > settings.data.imports.inlineMaxRows && (
              <span className="text-ink-soft">A file this large is imported in the background.</span>
            )}
          </div>
        </section>
      </div>
    </Card>
  );
}

function CheckResult({ check }: { check: ImportCheck }) {
  const figures = [
    ...Object.entries(check.metricValues).map(([metric, count]) => ({ label: METRIC_LABEL[metric] ?? metric, count })),
    ...(check.performanceRows > 0 ? [{ label: "Clicks, impressions, CTR or position", count: check.performanceRows }] : []),
  ].filter(({ count }) => count > 0);
  return (
    <div className="space-y-4">
      <dl className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        <Count label="Rows to import" value={check.validRows} sub={`of ${formatNumber(check.rows)} in the file`} />
        <Count label="New keywords" value={check.newKeywords} sub="added to your project" />
        <Count label="Already in your project" value={check.existingKeywords} sub="they get the file's figures" />
        <Count
          label="Rows left out"
          value={check.invalidRows}
          tone={check.invalidRows > 0 ? "caution" : undefined}
          sub={check.invalidRows === 0 ? "every row can be read" : check.duplicateRows > 0 ? `${formatNumber(check.duplicateRows)} of them repeat an earlier row` : "with the reason for each below"}
        />
      </dl>
      {figures.length > 0 && (
        <p className="text-ink-soft">
          Rows with figures:{" "}
          {figures.map(({ label, count }, i) => (
            <span key={label}>
              {i > 0 && ", "}
              {label} <strong className="font-medium text-ink tabular-nums">{formatNumber(count)}</strong>
            </span>
          ))}
          . They are kept as the file states them.
        </p>
      )}
      {check.warnings.map((warning) => <Notice key={warning} tone="caution">{warning}</Notice>)}
      {check.invalid.length > 0 && <LeftOut rows={check.invalid} total={check.invalidRows} />}
    </div>
  );
}

function Count({ label, value, sub, tone }: { label: string; value: number; sub: string; tone?: "caution" }) {
  return (
    <div className={cn("rounded-md border px-3 py-2.5", tone === "caution" ? "border-amber/40 bg-amber-wash" : "border-line bg-sunken")}>
      <dt className="text-xs font-medium text-ink-soft">{label}</dt>
      <dd>
        <span className="block text-xl font-semibold text-ink">{formatNumber(value)}</span>
        <span className="text-xs text-ink-soft">{sub}</span>
      </dd>
    </div>
  );
}

/** The rows that are not imported, each with its reason: none is dropped without saying so. */
function LeftOut({ rows, total }: { rows: InvalidRow[]; total: number }) {
  return (
    <div>
      <p className="mb-1 font-medium text-ink">
        Rows left out, and why{total > rows.length && ` (the first ${formatNumber(rows.length)} of ${formatNumber(total)})`}
      </p>
      <div className="relative max-h-64 overflow-auto rounded-md border border-line" role="region" aria-label="Rows left out" tabIndex={0}>
        <table className={TABLE.table}>
          <thead className={cn(TABLE.head, "sticky top-0")}>
            <tr>
              <th scope="col" className={cn(TABLE.th, "w-20")}>Row</th>
              <th scope="col" className={TABLE.th}>Column</th>
              <th scope="col" className={TABLE.th}>Why</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={`${r.row}-${i}`} className="border-t border-line">
                <th scope="row" className="px-2.5 py-1.5 ps-5 text-start font-normal tabular-nums">{formatNumber(r.row)}</th>
                <td className="px-2.5 py-1.5">{r.field ? (IMPORT_FIELD_LABEL[r.field] ?? r.field) : "Whole row"}</td>
                <td className="px-2.5 py-1.5 pe-5">{r.reason}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-1 text-xs text-ink-muted">To import them too, correct them in your file and import it again.</p>
    </div>
  );
}

// Step 3 -------------------------------------------------------------------------------------------

/** A large file while the worker reads or imports it. */
function Underway({ data, onClose, onDiscarded }: { data: ImportRun; onClose: () => void; onDiscarded: () => void }) {
  const path = useProjectPath();
  const end = useSearchAction();
  const run = data.run;
  const reading = data.status === "reading";
  const since = run?.status === "running" && run.startedAt ? formatDateTime(run.startedAt) : null;
  const what = reading ? "The file" : formatCount(data.rowCount ?? 0, "rows");
  const verb = reading ? "is" : "are";
  return (
    <Card>
      <div className="px-5 pt-4"><Steps current={1} /></div>
      <div className="space-y-3 px-5 py-5 text-[0.8125rem]">
        <h2 className="text-lg font-semibold wrap-anywhere text-ink">
          {reading ? "Reading" : "Importing"} {data.fileName}
        </h2>
        <p role="status">
          {since ? `${what} ${verb} being ${reading ? "read" : "imported"} since ${since}.` : `${what} ${verb} waiting in the background. ${waitingText("search", run) ?? ""}`}
        </p>
        <p className="text-ink-soft">
          {reading
            ? "You can leave this page. Once the file is read, you match its columns and see what will be saved."
            : "You can leave this page; the import goes on. Its keywords and figures appear all at once when it is done."}
        </p>
        {run?.note && <Notice tone="caution">{run.note}</Notice>}
        <ActionResult error={end.error} />
        <div className="flex flex-wrap gap-2">
          <Button onClick={onClose}>Import another file</Button>
          {reading ? (
            <Button variant="ghost" disabled={end.isPending} onClick={() => end.mutate({ path: path(`/imports/${data.id}/cancel`) }, { onSuccess: onDiscarded })}>
              Discard this file
            </Button>
          ) : (
            run && (
              <Button variant="ghost" disabled={end.isPending} onClick={() => end.mutate({ path: `/runs/${run.id}/cancel` })}>
                <Square aria-hidden /> Stop the import
              </Button>
            )
          )}
        </div>
      </div>
    </Card>
  );
}

function Finished({ data, onClose }: { data: ImportRun; onClose: () => void }) {
  const result = data.result ?? {};
  const count = (key: string) => Number(result[key] ?? 0);
  const imported = data.status === "committed";
  const performance = count("performanceRows");
  const metrics = Object.values((result.metricValues ?? {}) as Record<string, number>).reduce((a, b) => a + b, 0);
  const left = count("invalidRows");
  return (
    <Card>
      <div className="px-5 pt-4"><Steps current={imported ? 2 : 0} /></div>
      <div className="space-y-4 px-5 py-5 text-[0.8125rem]">
        <div className="flex items-start gap-2.5">
          {imported && <CircleCheck className="mt-0.5 size-6 shrink-0 text-teal" aria-hidden />}
          <div className="min-w-0" role={imported ? "status" : undefined}>
            <h2 className="text-lg font-semibold wrap-anywhere text-ink">{imported ? `${data.fileName} is imported` : `${data.fileName} was not imported`}</h2>
            <p className="text-ink-soft">
              {imported
                ? `${formatCount(count("validRows"), "rows")} saved${data.committedAt ? ` on ${formatDateTime(data.committedAt)}` : ""}${data.declaredSource ? `, from ${data.declaredSource}` : ""}.`
                : (data.error ?? NOT_IMPORTED[data.status] ?? "Nothing from it was saved.")}
            </p>
          </div>
        </div>
        {imported && (
          <ul className="list-disc space-y-0.5 ps-5">
            <li>{formatCount(count("addedKeywords"), "new keywords")}, {formatNumber(count("existingKeywords"))} were already in your project</li>
            {metrics > 0 && <li>{formatCount(metrics, "keyword figures")}, such as search volume</li>}
            {performance > 0 && <li>{formatCount(performance, "rows")} of clicks, impressions, CTR or position</li>}
            {count("addedToList") > 0 && <li>{formatCount(count("addedToList"), "keywords")} added to the list</li>}
            {left > 0 && <li>{formatCount(left, "rows")} left out, with the reasons below</li>}
          </ul>
        )}
        <div className="flex flex-wrap gap-2">
          {imported && performance > 0 && (
            <Button asChild variant="primary">
              <Link href={`/search/performance?source=import&file=${data.id}`}>See your search performance</Link>
            </Button>
          )}
          {imported && (
            <Button asChild variant={performance > 0 ? "secondary" : "primary"}>
              <Link href="/search/keywords?origin=import">See the imported keywords</Link>
            </Button>
          )}
          <Button onClick={onClose}>{imported ? "Import another file" : "Choose a file"}</Button>
        </div>
        {data.invalidRows && data.invalidRows.length > 0 && <LeftOut rows={data.invalidRows} total={Math.max(left, data.invalidRows.length)} />}
      </div>
    </Card>
  );
}

const NOT_IMPORTED: Record<string, string> = {
  cancelled: "It was discarded. Nothing from it was saved.",
  expired: "It waited too long and was removed. Upload it again to import it.",
};
