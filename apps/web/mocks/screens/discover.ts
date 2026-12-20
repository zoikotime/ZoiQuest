import type { ScreenSpec } from "@/features/screens/types";

const observed = { status: "Observed, present", tone: "positive" } as const;
const blocked = { status: "Rights blocked", tone: "critical" } as const;
const unavailable = { status: "Unavailable", tone: "neutral" } as const;
const partial = { status: "Partial", tone: "caution" } as const;

export const discovery: ScreenSpec = {
  id: "measurement-explorer",
  title: "Measurement Explorer",
  description: "Trace any figure back to the answers, questions and method behind it.",
  gate: "G1",
  kpis: [
    { label: "Question groups", value: "6", note: "Engine, language and intent" },
    { label: "Planned answers", value: "4,256", note: "United States, last 28 days" },
    { label: "Groups with results", value: "3", note: "Others are withheld or blocked" },
    { label: "Metric version", value: "v1", note: "Proposed, not approved" },
  ],
  table: {
    title: "Question group grid",
    columns: ["Engine", "Language", "Intent", "Class", "Completed", "Effective sample", "Status"],
    rows: [
      ["ChatGPT Search", "en-US", "Compare", "F1", "91%", "34", { status: "Descriptive only", tone: "info" }],
      ["ChatGPT Search", "en-US", "Purchase", "F1", "86%", "31", { status: "Descriptive only", tone: "info" }],
      ["Gemini app", "en-US", "Compare", "F1", "69%", "25", { status: "Withheld", tone: "caution" }],
      ["Gemini app", "en-US", "Learn", "F1", "67%", "22", { status: "Withheld", tone: "caution" }],
      ["Google AI Mode", "en-US", "Compare", "F1", "No data", "No data", blocked],
      ["Copilot API", "en-US", "Compare", "F2", "93%", "33", { status: "Descriptive only", tone: "info" }],
    ],
    note: "A group with no data is missing or blocked. It does not mean zero visibility.",
  },
  rail: {
    title: "Evidence and method",
    items: [
      ["Evidence preview", "Answer and source, masked where rights require it"],
      ["Method history", "Metric versions, calibration and breaks in series"],
      ["Comparison check", "Whether two groups can be compared fairly"],
      ["Sensitivity", "How results change with other weights"],
    ],
  },
  actions: ["Compare groups", "Export table"],
  rule: "Missing or blocked groups are never shown as zero visibility.",
};

export const questionCohorts: ScreenSpec = {
  id: "question-cohorts",
  title: "Market & Question Cohort Builder",
  description: "Design a representative tracking plan without inventing demand from AI users.",
  gate: "G1",
  kpis: [
    { label: "Demand evidence", value: "D2 + D4", note: "Licensed and exploratory, kept separate" },
    { label: "Cohort version", value: "v3 draft", note: "Frozen versions never change" },
    { label: "Targeted groups", value: "12 planned", note: "Engine, market and intent" },
    { label: "Sampling frame", value: "Exploratory", note: "Supports no demand claim" },
  ],
  table: {
    title: "Cohorts",
    columns: ["Cohort", "Market", "Language", "Questions", "Demand source", "Version", "State"],
    rows: [
      ["US category questions", "United States", "en-US", "200", "Demand D2, D4", "3", { status: "Frozen", tone: "positive" }],
      ["UK category questions", "United Kingdom", "en-GB", "120", "Demand D2, D4", "3", { status: "Frozen", tone: "positive" }],
      ["German category questions", "Germany", "de-DE", "110", "Demand D4", "3", { status: "Frozen", tone: "positive" }],
      ["Brand comparison watchlist", "United States", "en-US", "40", "Demand D5, synthetic", "1", { status: "Draft", tone: "info" }],
      ["French category questions", "France", "fr-FR", "90", "Demand D4", "1", { status: "Market not eligible", tone: "neutral" }],
    ],
    note: "Demand D4 and D5 questions are candidates. They are never shown as user volume.",
  },
  rail: {
    title: "Eligibility and cost review",
    items: [
      ["Source rights", "Granted, pending or blocked for each source"],
      ["Excluded markets", "Listed with the reason"],
      ["Synthetic questions", "D5 carries no demand estimate"],
      ["Projected usage", "Checked against the plan before freezing"],
      ["Sign-off", "An authorized analyst approves the version"],
    ],
  },
  actions: ["Create cohort", "Validate and check budget", "Freeze version"],
  rule: "Unauthorized demand sources are blocked, and synthetic questions never become user volume.",
};

export const observations: ScreenSpec = {
  id: "observations",
  title: "Observation Run Monitor",
  description: "Every planned capture, how it was made and why any are missing.",
  gate: "G1",
  kpis: [
    { label: "Scheduled", value: "120", note: "Latest run, from a frozen cohort" },
    { label: "Completed", value: "98", note: "Eligible observations only" },
    { label: "Unavailable", value: "12", note: "Does not mean the brand is absent" },
    { label: "Rights blocked", value: "10", note: "No collection was attempted" },
  ],
  table: {
    title: "Capture attempts",
    columns: ["Capture", "Surface", "Class", "Captured", "Status", "Reason"],
    // Only a completed capture can be opened. Blocked ones have no answer.
    links: { obs_201: "/observations/obs_201" },
    rows: [
      ["obs_201", "ChatGPT Search", "F1", "Dec 17, 04:40 UTC", observed, "Complete"],
      ["obs_202", "Google AI Mode", "F1", "Not captured", blocked, "No active source grant"],
      ["obs_203", "Copilot API", "F2", "Dec 17, 04:31 UTC", observed, "Complete"],
      ["obs_204", "ChatGPT Search", "F1", "Not captured", unavailable, "Provider timeout"],
      ["obs_205", "Gemini app", "F1", "Dec 17, 04:22 UTC", partial, "Layout changed, parser review"],
      ["obs_206", "Publisher totals", "P", "Not connected", unavailable, "Kept separate from captures"],
    ],
  },
  rail: {
    title: "Capture diagnostics",
    items: [
      ["Rights decision", "Receipt for each permitted or blocked path"],
      ["Surface version", "Which version of the interface was captured"],
      ["Interface and API comparison", "Shown side by side, never merged"],
      ["Retries", "Allowed only within existing rights and budget"],
    ],
  },
  actions: ["Retry eligible captures", "Export evidence manifest"],
  rule: "A blocked path cannot be retried through a workaround.",
};

export const observationDetail: ScreenSpec = {
  id: "observation-detail",
  title: "Answer & Evidence Inspector",
  description: "What the answer showed, what was inferred and what remains unknown.",
  gate: "G1",
  kpis: [
    { label: "Response class", value: "F1", note: "Permitted consumer capture" },
    { label: "Mention", value: "Present", note: "Extracted, then checked" },
    { label: "Citations", value: "1 verified", note: "A specific captured source" },
    { label: "Sponsored unit", value: "Not observed", note: "Never mixed with organic results" },
  ],
  visual: {
    kind: "answer",
    title: "Captured answer",
    heading: "Synthetic answer text",
    text: "Example Brand is one of the options mentioned for this category. One source describes a 12-month warranty. [1]",
    marks: ["Brand mention", "Factual claim", "Citation 1"],
    note: "The original text cannot be edited. Labels are added beside it.",
  },
  table: {
    title: "Interpretation",
    columns: ["Item", "Type", "Verdict", "Interpreter", "Review"],
    rows: [
      ["Example Brand", "Brand mention", "Verified brand match", "v3", { status: "Accepted", tone: "positive" }],
      ["12-month warranty", "Factual claim", "Conflicts with brand record", "v3", { status: "Contested", tone: "caution" }],
      ["publisher.example", "Citation", "Source resolved", "v3", { status: "Accepted", tone: "positive" }],
    ],
  },
  rail: {
    title: "Interpretation and challenge",
    items: [
      ["False match check", "Other entities with a similar name"],
      ["Rights and retention", "How long this capture may be kept"],
      ["Limits of this capture", "One session does not represent every user"],
      ["Report an error", "Creates a new review version"],
    ],
  },
  actions: ["Contest extraction", "Open investigation"],
  rule: "Evidence without a license is hidden, with the reason and an audit receipt.",
};

export const connectionsRights: ScreenSpec = {
  id: "connections-rights",
  title: "Connectors, Rights & Regional Eligibility",
  description: "Which sources are connected, what each may be used for, and where.",
  gate: "G1",
  kpis: [
    { label: "Active grants", value: "4", note: "Each with a purpose and expiry" },
    { label: "Rights blocked", value: "2", note: "Reasons are listed below" },
    { label: "Region policy", value: "Applied", note: "Data stays in the home region" },
    { label: "Supported surfaces", value: "By market", note: "No blanket global coverage" },
  ],
  table: {
    title: "Connections and source grants",
    columns: ["Source", "Permitted use", "Region", "Expires", "Status"],
    rows: [
      ["Online store", "Read and stage changes", "US", "Mar 31, 2027", { status: "Active", tone: "positive" }],
      ["CDN logs", "Read only, masked URLs", "US", "Jun 30, 2027", { status: "Active", tone: "positive" }],
      ["Search Console", "Owned-site access", "US, GB, DE", "Jun 30, 2027", { status: "Active", tone: "positive" }],
      ["ChatGPT Search capture", "Tenant analysis only", "US, GB, DE", "Jan 4, 2027", { status: "Active, expiring", tone: "caution" }],
      ["Google AI Mode capture", "None", "US", "No grant", { status: "Rights blocked", tone: "critical" }],
      ["Community forum data", "None", "All", "Commercial grant pending", { status: "Rights blocked", tone: "critical" }],
    ],
    note: "These connections are examples. No account or provider is connected.",
  },
  rail: {
    title: "Governance",
    items: [
      ["Grant version", "Consent and source terms on record"],
      ["Country and residency", "Policy applied before a source can be chosen"],
      ["Withdrawal", "Stops dependent pages and shows progress"],
      ["Shared index", "Admission is a separate decision from customer data"],
    ],
  },
  actions: ["Review grant", "Restrict scope", "Revoke"],
  rule: "A public source is not automatically cleared for pooling or commercial reuse.",
};
