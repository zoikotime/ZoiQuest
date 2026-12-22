# ZoiQuest

ZoiQuest shows how a brand appears in AI answers and web search, what holds it back, and what to improve first, with the evidence behind every figure. This repository holds the customer console.

> **Everything on screen is synthetic, except the Website menu,** which shows live data from the local backend. The backend runs locally with test identities only; there is no real sign-in or provider data.

## Tech stack

| Area | Choice |
|---|---|
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS 4, Radix UI, TanStack Query, Zod |
| Backend | Python 3.11, FastAPI, SQLAlchemy, Alembic, PostgreSQL, HTTPX, Crawl4AI |
| Tests | Vitest, Playwright, axe, pytest |
| Workspace | pnpm |

## Architecture

The console is in `apps/web`. The backend is one Python project, `apps/backend`, which holds the API and will hold the background workers and the AI agents. It is one codebase with clear modules, not separate services.

```
Browser -> Next.js console -> FastAPI -> business modules -> PostgreSQL
                                              ^
                        background workers and AI agents
```

The console only displays results. Rights checks, calculations and customer data separation belong to the backend.

## Install and start

You need Node.js 24 or later and pnpm 12 (`npm install -g pnpm`). Run these from the project root:

```
pnpm install
pnpm dev
```

Open http://localhost:3000. No environment variables are needed.

| Command | What it does |
|---|---|
| `pnpm dev` | Runs the app for development |
| `pnpm build`, then `pnpm start` | Runs the production version |
| `pnpm typecheck`, `pnpm lint`, `pnpm test` | Type check, lint and unit tests |
| `pnpm build`, then `pnpm test:e2e` | Browser and accessibility tests on port 3100. They use Microsoft Edge |
| `pnpm build`, then `pnpm test:live` | Walks through Website Intelligence against a running API (see below), on port 3200 |

For the browser tests, `E2E_PORT` changes the port and `E2E_BROWSER_CHANNEL` changes the browser (for example `chrome`).

To see the loading, empty, blocked and error states, use the **Synthetic data** button at the top of the Overview or a core workspace.

**Website Intelligence** (the Website menu: Overview, Websites, Public analysis) shows live data from the ZoiQuest API, not synthetic examples. The console's server forwards the browser's requests to the API (`/api/zq/v1/...`; only API paths, and changes only from the console's own pages) and adds the identity, so the browser holds none. Until sign-in exists, set a development test identity when starting the console; without one the Website pages say that no data is connected and request nothing:

```
ZQ_API_URL=http://127.0.0.1:8000 ZQ_DEV_IDENTITY=admin@zoiquest.test pnpm dev
```

`ZQ_API_URL` defaults to `http://127.0.0.1:8000`. In the console an admin adds a website, publishes the ownership token, has it checked, authorizes crawling and starts a crawl. Each crawl has an analysis page (health, findings by severity, what the checks covered, what to fix first and what needs an integration), its issues and recommendations with the evidence of every finding, its pages with click depth and links, and its structure. A site's page shows its crawl history, and two crawls can be compared. Public analyses are listed apart from owned sites and never show ownership steps.

To walk through all of this in the browser against a running API, worker and two local test websites (it adds sites and crawls to the development database):

1. In `apps/backend`, run `.venv\Scripts\python -m tests.support.journey_site`, and start the API and the worker with `ZQ_LOCAL_TEST_SITES={"shop.test": 18791, "public.test": 18792}`.
2. Create a new admin test identity with `app.cli create-test-identity` (a new one each time, since a site is added once per organization).
3. From the project root, run `pnpm build`, then `ZQ_API_URL=<the API's address> ZQ_DEV_IDENTITY=<that identity> pnpm test:live`.

## Backend

The backend needs Python 3.11 and its own PostgreSQL database. On Windows, from `apps/backend`:

```
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install --no-cache-dir --require-hashes -r requirements.lock
scripts\setup-database.ps1          # once: creates a local database cluster and writes .env
scripts\database.ps1 start          # start | stop | status
.venv\Scripts\python -m alembic upgrade head
.venv\Scripts\python -m alembic -x db=test upgrade head
.venv\Scripts\python -m app.cli create-test-identity --email admin@zoiquest.test
.venv\Scripts\python -m uvicorn app.main:app --port 8000
.venv\Scripts\python -m app.worker        # runs crawls; --once runs one and exits
```

`setup-database.ps1` uses an existing PostgreSQL 18 installation's programs and creates a separate cluster that listens on this computer only. The settings are in `.env.example`. Requests name a test identity in the `X-ZoiQuest-Test-User` header; production refuses test identities. API documentation is at http://localhost:8000/docs outside production.

| Command (from `apps/backend`) | What it does |
|---|---|
| `.venv\Scripts\python -m pytest` | Backend tests, using the test database and a local test website on 127.0.0.1 |
| `.venv\Scripts\python -m ruff check .` and `ruff format --check .` | Lint and formatting |
| `.venv\Scripts\python -m tests.support.local_site` | Runs the local test website on port 18765 |
| `.venv\Scripts\python -m tests.support.measurement_site` | Runs the generated 1,000-page measurement website on 127.0.0.1 |
| `.venv\Scripts\python -m tests.support.measure --out <file>.json` | Crawls the measurement website three times against the test database and a temporary content folder, then writes timings, memory, database and storage sizes. It empties the test database before and after |
| `.venv\Scripts\python -m tests.support.measure_checks --out <file>.json` | Crawls the measurement website at three versions, times the technical checks and their API, and compares the findings of 12 rules, and the new and resolved findings between versions, with those expected from the generated pages. It empties the test database before and after |

**Owned websites.** A site is fetched only after its owner proves control, with a file at `/.well-known/zoiquest-site-verification.txt` or a `zoiquest-site-verification` meta tag on the home page, and an admin authorizes it. Fetching allows only http and https on the standard ports, checks that every address a host resolves to is public, connects to the checked address, checks every redirect against the verified site, sends no cookies, and limits time, size and redirects. Pages are processed without a browser into Markdown, links (internal, external and site variants, with their `rel` values), images (alt text, size, `srcset`, lazy loading), headings, titles, descriptions, canonicals, `hreflang`, meta refresh, robots meta tags and the X-Robots-Tag header, Open Graph and Twitter tags, JSON-LD (each block's state: valid, invalid, empty or too large to read, and each item's types, `@context` and property names), the order of headings, scripts, stylesheets and frames an https page loads over http, links whose only content is images (and which of them have no accessible name), and the canonical and `hreflang` given in the HTTP `Link` header. JavaScript is not run; an estimate of how much a page depends on it (likely, possible or unlikely, with reasons) is recorded instead. Each page records the extractor version and whether extraction and Markdown succeeded. Markdown is skipped for pages over 2 MB of HTML (`ZQ_MARKDOWN_MAX_HTML_BYTES`), and the page says so.

**Crawls.** An admin starts a crawl of an authorized site through the API, and the worker runs it. The worker reads robots.txt first and follows the rules for `ZoiQuestBot`, or for `*` when there is no such group. A missing robots.txt (4xx) means no rules; a robots.txt that cannot be read (5xx, 429 or a timeout) stops the crawl before any page is requested. Sitemaps listed in robots.txt and at `/sitemap.xml` are read, including sitemap indexes and gzip files. Pages are fetched one at a time, 1 second apart by default (never less than 500 ms in production) and longer if robots.txt asks, and each address is queued once. Limits cover pages, depth, discovered addresses, run time, page size and timeouts, and a crawl stops after repeated failures. A site has one active crawl at a time. Cancelling stops a crawl after the current request. A crawl whose worker stops is resumed by the next worker from its stored queue. Progress shows discovered, queued, completed, skipped and failed addresses, with reasons. When a crawl ends it records its coverage: complete only when it finished its queue, no limit left addresses out and every page requested was read or gave a known status; otherwise partial, with the reason, or none. robots.txt and the sitemaps the crawl read are supporting resources: a link to one is recorded with the answer it gave, never fetched again as a page, and never counted as a page left unread, and a crawl that used exactly its page limit with nothing left to fetch has finished. The response says where the coverage comes from (`basis`): `recorded` when the crawl ended; for a crawl recorded under an older definition of coverage, a review of its retained records (the address list, sitemaps and robots.txt answer; never its pages), which is `unchanged`, `recomputed` (the recorded value is kept beside it, under `recorded`), `outdated` (the records cannot settle it, so the recorded value stays in use) or `not_reviewed` until then. Page text is decoded as browsers do (byte-order mark, then the HTTP charset, then the page's own declaration), and a page that cannot be read is recorded as such, never as missing data. Each crawl also records every step of each redirect, which addresses its sitemaps list (including ones found another way first), the sitemap entries it refused (outside the site, or unreadable) and the entries the discovery limit left out, and a copy of robots.txt in the organization's content store, so the rules for search engines such as Googlebot and Bingbot can be read later. Crawls made before these were recorded keep them as unknown, never as absent. Members can read crawls; only admins start, resume and cancel them. A site's crawls run one at a time per host, even across organizations.

**Content storage.** A content store keeps the exact bytes of a page, compressed with gzip and named by their SHA-256, in a folder on D: (`ZQ_CONTENT_ROOT`, default `D:\ZoiQuestLocal\content`; E: or another drive can be set). Owned-site and public-site content are kept in separate folders with separate budgets (10 GB and 5 GB; 5 GB and 2 GB per organization), and each organization has its own folder, so identical content is stored once per organization and never shared between organizations. A file is written to a temporary name, flushed, read back and checked, then renamed into place; it is never overwritten, and every read checks the content against its hash. Content nothing refers to is moved to a trash folder only after an hour and deleted an hour later, and the store refuses to delete anything outside its folder or to use a folder that holds other files. Writing stops when free space falls below 8 GB, new crawls are refused below 15 GB, and a warning starts below 25 GB. Every page a crawl reads is stored: its original bytes and Markdown in the content store, and a snapshot in the database with the extractor version, the extracted facts, its links and its images (up to 5,000 links and 2,000 images a page; the totals are always kept). A page whose HTML cannot be read is stored too, so a later extractor can process it. Every row carries its organization, and the database refuses a reference to another organization's content or to the other mode's content; a crawl must have its site's mode, so an owned site is never crawled as a public one or the reverse. Before each page the crawl checks free space and the budgets; when either runs out it pauses with the reason and keeps its queue, and an admin resumes it (`POST /v1/orgs/{org}/crawls/{id}/resume`) once there is room. A new crawl does not start, and a paused one does not resume, with less than 15 GB free or a budget used up. If a page cannot be stored it is recorded as failed and the crawl goes on, and the crawl's coverage is not complete.

**Conditional requests.** When an earlier crawl stored a page with a well-formed `ETag` or `Last-Modified`, the next crawl asks for it with `If-None-Match` or `If-Modified-Since` (sent to that address only, never to a redirect target). A 304 answer means the stored copy is processed again with the current extractor and no new content is stored; its links are still followed and it counts as analysed. Headers a 304 leaves out keep their stored values; when the stored copy predates recording the `Link` header, that header is recorded as unknown. A changed page is stored beside the old copy, which is never overwritten. Malformed validators and dates in the future are ignored, a stored copy that cannot be read is fetched again in full, and a 304 to a request that did not ask for one is recorded as an unread page. `ZQ_CRAWL_CONDITIONAL_REQUESTS=false` turns this off.

**Retention and clean-up.** Each owned site keeps the stored pages of its latest 5 completed crawls, plus one pinned baseline whatever its age; an admin pins a completed crawl with `POST /v1/orgs/{org}/crawls/{id}/pin` (pinning another crawl of the site replaces it) and unpins it with `DELETE` on the same address. Public-site analyses keep 3 crawls for at most 90 days. Failed and cancelled crawls keep their pages for 30 days (7 for public sites). When a crawl's pages are removed, its summary stays (status, counts, coverage, address list) and shows `pagesRemovedAt`; summaries go after 24 months (12 for public sites), except a pinned one. Running, queued and paused crawls are never touched, and content another page still uses is never released: the database refuses it. The clean-up also releases content that no page uses (left by a deleted site), sweeps partial writes and unused files to trash and empties the trash after the grace period, deletes quarantined files after 30 days, and sets aside the files of an organization that no longer exists for 7 days before deleting them. Links and junctions are never followed. Run it from `apps/backend`:

```powershell
.venv\Scripts\python -m app.cli storage-cleanup            # a dry run: shows what would be removed
.venv\Scripts\python -m app.cli storage-cleanup --apply    # removes it
.venv\Scripts\python -m app.cli storage-check [--verify-content] [--fix-usage]
```

An idle worker also runs it once a day (`ZQ_STORAGE_CLEANUP_INTERVAL_HOURS`, 0 to turn off). Only one clean-up runs at a time, and each run is recorded. The first applied clean-up binds the content folder to its database, and a clean-up against a folder of another database is refused, so one database never removes another's files. Storage writes lock the whole mode, so organizations writing at the same moment cannot together exceed the mode's budget.

**Reading crawl results.** Organization members can read, under `/v1/orgs/{org}`:

| Endpoint | What it returns |
|---|---|
| `GET /crawls/{id}/pages` | The crawl's stored pages, 50 by default and up to 200 at a time; follow `nextCursor`. Filters: `extraction`, `markdown`, `notModified`, `httpStatus`, `urlContains`, `issue` (`missing_title`, `missing_description`, `multiple_titles`, `multiple_descriptions`, `missing_canonical`, `javascript_likely`) |
| `GET /crawls/{id}/pages/{page}` | One page: its facts, every extracted signal, and whether its HTML and Markdown files are present |
| `GET /crawls/{id}/pages/{page}/links`, `/images` | The page's links (filter `kind`, `nofollow`) and images (filter `missingAlt`), by cursor |
| `GET /crawls/{id}/pages/{page}/content?format=html\|markdown` | The stored bytes, checked against their SHA-256 first, as a plain-text download that a browser never renders (`nosniff`, a sandboxing content policy). Each download is audited |
| `GET /crawls/{id}/results` | Totals over the crawl's pages: extraction, Markdown, HTTP statuses, issues, links and images |
| `GET /sites/{id}/comparisons` | Two crawls matched by address: added, dropped, changed (with the fields that changed) and unchanged pages. By default the latest completed crawl against the pinned baseline, or else the previous crawl; `base` and `target` choose others |
| `GET /storage` | The organization's own stored bytes, budget, retention rules, whether a crawl may start, and the drive's level (never other organizations' usage or the exact free space) |

Content states are kept apart: `stored`; `unavailable` (it should be stored but cannot be read now, answered with 503 `content_unavailable`); `not_generated` (Markdown skipped for a large page, or not attempted); `failed`; and `removed` (retention removed the crawl's pages: lists say so and single pages answer 410 `content_removed`). Content that fails its hash check is never sent (500 `content_integrity_failed`). A page whose HTML could not be read has no facts (null, not zero), and a comparison changes only its `extraction` field. When either crawl's coverage is not complete, or different extractor versions processed them, the comparison says so: added and dropped pages are then not certain.

**Technical checks.** When a crawl finishes, the worker checks it against a set of rules, using only what the crawl stored; the site is not contacted again. Each rule counts the crawl's addresses as passed, errors (the stored evidence shows the problem), warnings (a likely problem, or one that depends on intent) or not checked (with the reason, such as not crawled, blocked by robots.txt or unreadable), and separately counts the addresses it does not apply to. A rule is passed only when everything it applies to was checked; a rule that compares pages across the site, such as duplicate titles, is incomplete on a partial crawl and says so. Severities are critical, high, medium and low, fixed per rule. Each finding keeps its evidence and a fingerprint that identifies it in later crawls. Each check is compared with the site's previous completed crawl, judged again from its stored data with the current rules: a finding is new (with what its address was before: passed, not checked, not applicable or not met), persisting, or changed (severity, kind or evidence, ignoring values that differ in every crawl), and keeps the first crawl known to report it. A finding that is gone is resolved only when its subject was checked again and passed; otherwise it is not rechecked (not checked, not in the crawl, or the page answered an error), no longer applies, or is now part of another finding. When retention removed the previous crawl's pages, its stored findings are compared instead. A first crawl, and checks stored before this comparison existed, show no change rather than "new". There are 102 rules (rule set 5), each with its reason, detection, fix and limits: HTTP status (server and client errors, rate limits, no answer, slow or very large responses), redirects (loops, limits, chains with each step, redirects to errors, temporary and unfollowed redirects, a step from https to http, meta refresh), indexing (noindex and nofollow for all crawlers, Googlebot or Bingbot, an intentional noindex being low and a noindex home page critical; noindex pages still listed in a sitemap or named by other pages; robots.txt missing or unreadable; robots.txt blocking the whole site, the home page or single pages for Googlebot, Bingbot or the `*` group, each judged by its own group as RFC 9309 sets out, with a whole-site block reported once rather than again for each page or sitemap entry; a site served over http), titles, descriptions, page language (checked against ISO 639-1 and ISO 3166-1 codes), viewport, decoding problems and Open Graph tags, headings (H1, and levels skipped in page order), images (alt text, address, size, http images on https pages, image-only links without a name), http scripts, stylesheets and frames on https pages, links (to the other form of the site, broken internal links and links to redirects, each naming the pages that link, and pages that only a sitemap reaches, which no stored page links to with a followed link, judged only when the crawl's coverage is complete; pages more than 3 clicks from the home page, and pages that other pages link to only with `rel="nofollow"`, both also judged only on complete coverage), the page's likely need for JavaScript, identical pages at different addresses, structured data (invalid JSON, blocks too large to read, missing `@context` or `@type`, common types missing expected properties), sitemap files (none, failed, invalid, not listed in robots.txt, cut short, on another host) and their entries (refused, broken, redirected, blocked, noindex, not canonical, and pages missing from every sitemap), canonicals (on the page, in the HTTP `Link` header, and the page they name: an error, a redirect, noindex, blocked, or naming another canonical) and hreflang (on the page, return links, and alternates that fail, have noindex or name another canonical), and content (thin pages under 150 words of main text, groups of pages whose main text is at least 90% the same, and English text that is hard to read). Main text is the stored HTML without navigation, headers, footers, forms and scripts, and without text that repeats on half the pages or more; a page whose HTML was not kept, or that likely needs JavaScript, is not checked rather than counted as thin. Main text is read up to its first 10,000 words. How much two pages are the same is the share of their 5-word sequences they have in common: worked out exactly when each page has at most 1,024 different sequences, and otherwise estimated from a sample of 1,024 chosen the same way on every page, which the finding marks as `estimated`. Rules that need data crawls record from extractor version 3 on show "not checked" for older crawls, which are not processed again. A finding stored by an older rule set, from a rule revised since, is not rechecked (`rule_changed`) rather than resolved when it is gone. Results are read through the API (organization members read; admins run a crawl's checks again): `GET /v1/orgs/{org}/crawls/{crawl}/checks` (the run, its coverage and each rule's counts with not-checked reasons; filters `state`, `group`), `/checks/findings` and `/checks/findings/{id}` (filters for severity, kind, rule, group, change, subject and address text; lists are paged by cursor and leave out evidence, which a single finding includes), `/checks/resolutions` and `/checks/resolutions/{id}` (the previous crawl's findings that are gone, and why), `/pages/{page}/findings`, `GET /v1/orgs/{org}/checks/rules` (the rule catalogue), `GET /v1/orgs/{org}/sites/{site}/checks/changes` (new, persisting, changed and gone findings between two crawls: by default the latest checked crawl against the pinned baseline, or else the crawl it was compared with; `base` and `target` choose others) and `POST /v1/orgs/{org}/crawls/{crawl}/checks/run`. Between a crawl and the one it was compared with, the stored comparison is returned; between other crawls it is worked out when read, and a gone finding is judged by checking the target crawl again from its stored data, or shown as undetermined when that crawl's pages were removed. To check a crawl again, from `apps/backend`:

```powershell
.venv\Scripts\python -m app.cli run-checks --crawl <crawl id>   # replaces its earlier result
.venv\Scripts\python -m app.cli run-checks --pending            # every finished crawl not yet checked
```

An idle worker also checks finished crawls that have no result yet, or a result from an older rule set. A crawl whose pages retention removed keeps its last result. When a check fails, a crawl's completed result is kept (shown as outdated when its rule set is older) and the failure is noted on it (`recheckFailed`); the worker does not retry it with the same rule set, and an admin can run it again. A completed check replaces the result and the note.

To review the coverage of crawls recorded under an older definition of coverage (a dry run unless `--apply` is given):

```powershell
.venv\Scripts\python -m app.cli review-coverage [--crawl <crawl id>] [--apply]
```

**Structure, health and recommendations.** Click depth is worked out from the links the crawl stored: the shortest path of followed links from the home page, where a redirect is not a click and a page whose robots directives say nofollow passes no links. When coverage is incomplete, or a page had more links than were stored, a depth is an upper bound (`at_most`) and a page without a path is `unknown`, never 0; counts that need the whole site, such as pages no other page links to, are withheld (null). `GET /v1/orgs/{org}/crawls/{crawl}/structure` gives depths, link totals, inbound links and sections; `/structure/pages` lists pages with their depth, links in and out, sitemap membership and indexability (filters `depth`, `depthStatus`, `section`, `inboundMax`, `urlContains`; sorted by depth, links in, links out or address; paged); `/structure/pages/{page}` gives one page and `/structure/pages/{page}/inbound` the pages that link to it, with anchor text and nofollow. `GET /v1/orgs/{org}/crawls/{crawl}/checks/score` gives a provisional health score, method `rule-pass-share-1`, until the index weights are approved: each rule counts once, its share is passed plus half its warnings over what it judged, rules are weighted by severity (critical 10, high 5, medium 3, low 1), what was not checked is left out, and rules that compare the whole site count only on complete coverage. The score is withheld when the crawl has no coverage, when less than half of what the rules apply to was judged, or when no rule counted. It also lists what no rule can see without an integration: Core Web Vitals, rankings and traffic, keyword relevance, backlinks and content only JavaScript adds. `GET /v1/orgs/{org}/crawls/{crawl}/recommendations` gives one recommendation per rule with issues, ordered by severity, confidence (confirmed by errors, or likely) and share of pages affected, with why it matters, how to fix it, how it is detected, its limits and up to five findings as evidence. `GET /v1/orgs/{org}/website/overview` sums up every site's latest crawl and latest checked results for the console.

**Public Website Analysis.** An admin can add a site the organization does not own (`POST /v1/orgs/{org}/public-sites` with the address, a purpose (`competitor_research`, `client_or_prospect_audit`, `market_research` or `own_site_without_access`) and `confirmLawfulPurpose`). It is kept apart from owned sites, with its own content folder, budgets and retention, and never goes through ownership proof; ownership steps refuse it. Its first crawl reads at most 25 pages, at least 1 s apart, and a larger one (up to 500 pages) is allowed only after a completed crawl stopped at its page limit. robots.txt is always followed, and hosts on the opt-out list, with their subdomains, are refused. Crawling real third-party sites stays switched off (`ZQ_PUBLIC_ANALYSIS_ENABLED`, false) until the legal review is complete; outside production, configured local test sites can be analysed this way. Switching it on is not enough: a public crawl of a real site also needs `ZQ_PUBLIC_POLICY_VERSION` (the policy version the legal review approved), `ZQ_CRAWLER_INFO_URL` (the published crawler information page, which the user agent then names: `ZoiQuestBot/1.0 (+address)`) and `ZQ_CRAWLER_CONTACT` (an email or web address for site owners; web addresses must be https in production). Without them it is refused as `public_analysis_not_ready`. The safeguards:

- **Limits**, configurable, over a rolling 24 hours. Per organization: `ZQ_PUBLIC_MAX_ACTIVE_CRAWLS_PER_ORGANIZATION` (1) public crawls at once, `ZQ_PUBLIC_MAX_NEW_SITES_PER_DAY` (10) new public sites and `ZQ_PUBLIC_MAX_PAGES_PER_DAY` (2,000) pages, where a running crawl counts at its page limit. Per analysed site, across all organizations: `ZQ_PUBLIC_MAX_CRAWLS_PER_HOST_PER_DAY` (3) crawls. Over a limit the API answers 429 `quota_exceeded`, with `Retry-After` when it can be worked out; the per-site message never says who else analysed the site.
- **Text and data mining reservations (TDMRep).** A public crawl reads `/.well-known/tdmrep.json` after robots.txt, as well as each page's `tdm-reservation` header and meta tag. Pages whose rights are reserved are not stored or analysed, their links are not followed, and those the file reserves are never requested; coverage is then partial (`tdm_reserved`). A file that cannot be read reliably stops the crawl before any page (`tdm_unreachable`, `tdm_invalid`), and a file that reserves the whole site ends it with nothing read. Owned crawls do not read it.
- **Decision record.** Each time a public crawl starts or resumes, the audit log records why it went ahead or stopped (`public_crawl.decision`): policy version, purpose, source grant, opt-out check, robots.txt and TDMRep results, user agent, limits and delay.
- **Opt-out.** Adding a host revokes every public site of that host and its subdomains in every organization, stops running crawls before their next page, and deletes their crawls and stored pages (the files go at the next storage clean-up). Each site stays only as a record that its owner opted out, and the command prints a receipt per organization. Reads of those crawls then answer 410 `opted_out`. Removing a host lets organizations add it again, with a new purpose confirmation.
- **No downloads.** Full copies of public pages cannot be downloaded (`ZQ_PUBLIC_CONTENT_DOWNLOADS`, false): the page content endpoint answers 403 `public_download_not_allowed`.
- **No sign-in.** Pages that answer 401 or 407 are recorded as needing a sign-in, and their bodies are never read.

`GET /v1/orgs/{org}/public-analysis` says what is available, what is still missing, the limits and the organization's use of them. The crawler's information page is drafted in `apps/web/public/zoiquestbot.html` (served by the console at `/zoiquestbot.html`). It stays a draft, not published, until its contact address, the crawler's network addresses and the legal review are settled. To manage the opt-out list, from `apps/backend`:

```powershell
.venv\Scripts\python -m app.cli opt-out add --host example.com --source email --reason "Owner asked by email"
.venv\Scripts\python -m app.cli opt-out remove --host example.com --source email
.venv\Scripts\python -m app.cli opt-out list
```

**Checks measured and validated.** On the generated measurement website (synthetic test data, not a real website), crawled three times at different versions on the same 12-core Windows laptop:

| Measured | Result |
|---|---|
| Accuracy | For 12 rules (server and client errors, very large pages, broken internal links, links to redirects, linked pages blocked by robots.txt, JavaScript-only pages, missing descriptions, Open Graph, canonicals, image alt text and sizes), the findings on all 1,017 addresses matched those worked out from the generated HTML exactly at all three versions: no false positives and nothing missed. The new and resolved findings between versions, stored and worked out against the pinned crawl, also matched exactly |
| Checks of a 1,000-page crawl | All 102 rules: 79 s for a first crawl; 169 and 284 s from the second on, which includes checking the previous crawl again (83 and 163 s) and storing about 5,600 findings with their changes (7 to 22 s), on a laptop whose processors were mostly busy with other programs. Most of the time goes to the content rules, which read the main text of every page (7 million words here, as the generated pages are long); before they existed the checks took 5 to 19 s. The text step was made about 18% faster afterwards, with identical results. At most 257 MB of memory for the worker, crawling included |
| Storage | About 5,600 findings a crawl; 12.4 MB for three crawls' findings (16,846 rows), in a 63 MB database |
| Reading results | A crawl's checks 27 ms; 200 findings 48 to 54 ms (73 KB); one finding with its evidence 31 ms; a page's findings 33 ms; the rule catalogue 18 ms; changes against the compared crawl 0.44 s; changes against the pinned crawl, worked out when read, 1.5 to 1.8 s; the structure 0.5 s when first read and 31 ms after; 200 structure pages 30 ms (64 KB); 50 inbound links 123 to 203 ms; the score 68 ms; recommendations 78 ms (22 KB); the website overview 91 ms |
| Retention | After the latest crawl's pages were removed, its 5,606 findings stayed readable, its page findings answered 410, and its gone findings against the pinned crawl showed as undetermined |

**Limits and measured defaults.** An owned-site crawl reads 100 pages unless it asks for more, up to 1,000 (`ZQ_CRAWL_MAX_PAGES_LIMIT`), and stops after 60 minutes (`ZQ_CRAWL_MAX_DURATION_MINUTES`). The page limit counts every address requested, broken links and redirects included. The worker checks its own memory before each page: above 350 MB it logs a warning once, and above 500 MB, if a garbage collection does not bring it back below, the crawl pauses with the reason `memory_high` and keeps its queue, and an admin resumes it (`ZQ_WORKER_MEMORY_WARN_BYTES`, `ZQ_WORKER_MEMORY_PAUSE_BYTES`). Each process holds at most 2 database connections, plus 3 more for short bursts (`ZQ_DATABASE_POOL_SIZE`, `ZQ_DATABASE_MAX_OVERFLOW`).

These defaults come from crawls of the generated measurement website, which is synthetic test data on this computer and not a real website. Its 1,000 pages (70 MB of HTML; median page 52 KB, three pages over 2 MB, ten JavaScript-only pages) are served without delay, with 17 extra addresses for broken links, redirects and server errors. On a 12-core Windows laptop with 8 GB of memory:

| Measured | Result |
|---|---|
| First full crawl (1,017 requests, no delay) | 203 s, about 0.2 s of work a page; the worker used 65% of one core and at most 214 MB of memory |
| Repeat crawl after 86 pages changed | 209 s; 914 pages answered 304 and 85 were compared as changed (one had a new date but the same bytes); at most 106 MB |
| Default crawl (100 pages, 1 s apart) | 109 s, ending as partial with the reason `page_limit`; at most 162 MB |
| Time per page, first crawl | Fetch 24 ms, extraction 32 ms (0.2 to 0.3 s for pages over 100 KB, up to 1.6 s on a busy computer), two checked file writes 23 ms each, database records 23 ms |
| Database | 26 MB after the first crawl and 37 MB after the second; links are the largest table (29,520 rows a crawl) |
| Content store | 1,988 files, 26 MB on disk for 130 MB of content (gzip, 4.9 times smaller); the repeat crawl added 2.2 MB |
| Reading results | 200 pages in 90 to 110 ms, one page 41 ms, a content download 43 ms, crawl totals 160 to 220 ms, a comparison of 1,000 pages 200 to 225 ms |
| Maintenance | Clean-up dry run 1 s; checking every stored file against its hash 4 to 6 s |

So a 1,000-page site at the default 1 s delay takes about 20 minutes, and a slower site 30 to 50 minutes. Times on a busy computer were about twice as long; real websites add their own response times.

## Project structure

```
apps/web/
  app/          Routes. Every console page is under (console)
  components/   ui (controls), shell (menu, scope bar), evidence (statuses, proof, sources),
                data (shared table), charts
  features/     overview (the dashboard), workspace (shared layout of the core workspaces),
                ai-search, evidence (inspector and records), comparison,
                screens (shared layout for the other pages)
  lib/          Data contracts, menu, core workspaces, release gates, status vocabulary, formatting
  mocks/        All synthetic data
  tests/        unit and e2e

apps/backend/
  app/          main.py (the FastAPI app), api (routes), auth (identities, organization access),
                core (settings, request IDs, errors, memory), db, models, sites (registration, ownership
                proof, page preview), fetching (address checks, safe fetcher), processing (HTML),
                crawling (robots.txt, sitemaps, crawl queue and runner), checks (technical rules and their results), pages (reading stored results), storage (page content
                on disk); worker.py runs crawls
  migrations/   Alembic database migrations
  scripts/      Local database setup, start and stop
  tests/        pytest tests, fixtures, the local test website and the generated measurement website
```

Each feature gets its results only through its own `service.ts`, which is where FastAPI will connect. Scope options and brand details still come from `mocks/` through `components/shell/console-provider.tsx`.

Any page can open an evidence record by its ID, for example `/website?evidence=ev_agent_403`.

The Answers list keeps its filters in the address, so any figure can link to the answers behind it, for example `/ai-search/answers?record=ev_warranty`. The filters are defined in `lib/answers.ts`.

## Credits

This product includes software developed by UncleCode (https://x.com/unclecode) as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai). Crawl4AI is licensed under the Apache License 2.0. See `NOTICE`.
