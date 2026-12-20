# ZoiQuest

ZoiQuest shows how a brand appears in AI answers and web search, what holds it back, and what to improve first, with the evidence behind every figure. This repository holds the customer console.

> **Everything on screen is synthetic.** There is no backend, sign-in or real provider data yet.

## Tech stack

| Area | Choice |
|---|---|
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS 4, Radix UI, TanStack Query, Zod |
| Backend (not started) | Python, FastAPI, PostgreSQL |
| Tests | Vitest, Playwright, axe |
| Workspace | pnpm |

## Architecture

The console in `apps/web` is the only part that exists today. The backend will be one Python project, `apps/backend`, holding the API, the background workers and the AI agents. It is one codebase with clear modules, not separate services.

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

For the browser tests, `E2E_PORT` changes the port and `E2E_BROWSER_CHANNEL` changes the browser (for example `chrome`).

To see the loading, empty, blocked and error states, use the **Synthetic data** button at the top of the Overview or a core workspace.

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
```

Each feature gets its results only through its own `service.ts`, which is where FastAPI will connect. Scope options and brand details still come from `mocks/` through `components/shell/console-provider.tsx`.

Any page can open an evidence record by its ID, for example `/website?evidence=ev_agent_403`.

The Answers list keeps its filters in the address, so any figure can link to the answers behind it, for example `/ai-search/answers?record=ev_warranty`. The filters are defined in `lib/answers.ts`.
