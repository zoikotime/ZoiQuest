import type { ScreenSpec } from "@/features/screens/types";

export const paidOrganic: ScreenSpec = {
  id: "paid-organic",
  title: "Paid vs Organic Answer Intelligence",
  description: "Visible sponsored units, kept separate from earned mentions and citations.",
  gate: "G2",
  kpis: [
    { label: "Organic mentions", value: "Observed", note: "Eligible F1 answers only" },
    { label: "Sponsored presence", value: "Observed", note: "Where paid units are visible" },
    { label: "Ad inventory", value: "Limited", note: "Supported surfaces only" },
    { label: "Attribution", value: "Not causal", note: "No spending effect is implied" },
  ],
  table: {
    title: "Placement evidence",
    columns: ["Placement", "Surface", "Captured", "Classification"],
    rows: [
      ["Answer mention with source", "ChatGPT Search", "Dec 16, 2026", { status: "Organic", tone: "positive" }],
      ["Labelled unit beside answer", "ChatGPT Search", "Dec 16, 2026", { status: "Sponsored", tone: "modeled" }],
      ["Product recommendation", "Gemini app", "Dec 15, 2026", { status: "Commerce, organic", tone: "info" }],
      ["Promotional panel", "Gemini app", "Dec 15, 2026", { status: "Not classified", tone: "neutral" }],
    ],
    note: "No captured ad does not mean there were no ads in the market.",
  },
  rail: {
    title: "Paid evidence limits",
    items: [
      ["Surface support", "Whether paid units can be captured"],
      ["Market permission", "Checked for each market"],
      ["Competitor placements", "Compared on the same surface only"],
      ["Campaigns and spend", "Handled outside ZoiQuest only"],
    ],
  },
  actions: ["Inspect ad evidence", "Create external action proposal"],
  rule: "Missing paid evidence is never counted as zero spend or zero share.",
};

export const commerceReadiness: ScreenSpec = {
  id: "commerce-readiness",
  title: "Agentic Commerce Readiness",
  description: "Whether product data and checkout are ready for AI shopping surfaces.",
  gate: "G2",
  kpis: [
    { label: "Feed coverage", value: "Partial", note: "Connected products only" },
    { label: "Price match", value: "2 exceptions", note: "Sampled products" },
    { label: "Checkout support", value: "Candidate", note: "Depends on the protocol" },
    { label: "AI shopping card", value: "Observed", note: "One surface only" },
  ],
  table: {
    title: "Readiness checklist",
    columns: ["Check", "Scope", "Last checked", "Result"],
    rows: [
      ["Merchant identity", "US storefront", "Dec 16, 2026", { status: "Passed", tone: "positive" }],
      ["Feed integrity", "US storefront", "Dec 16, 2026", { status: "Partial", tone: "caution" }],
      ["Product facts match", "Sampled products", "Dec 16, 2026", { status: "Failed", tone: "critical" }],
      ["Sandbox checkout", "US storefront", "Never", { status: "Not verified", tone: "neutral" }],
    ],
    note: "Passing these checks does not certify live checkout.",
  },
  rail: {
    title: "Before live use",
    items: [
      ["Protocol readiness", "Not the same as live checkout"],
      ["Sandbox receipt", "Proof of a completed test order"],
      ["Payment authority", "Needs separate consent"],
      ["Checkout actions", "Off by default"],
    ],
  },
  actions: ["Run sandbox check", "Prepare feed fix"],
  rule: "Transactions are never advertised before an end-to-end certified test.",
};

export const feedParity: ScreenSpec = {
  id: "feed-parity",
  title: "Feed & Checkout Parity Inspector",
  description: "Differences between the site, the product feed and what AI answers show.",
  gate: "G4",
  kpis: [
    { label: "Products matched", value: "98.4%", note: "Sampled subset" },
    { label: "Price mismatches", value: "2", note: "Same currency" },
    { label: "Stock mismatches", value: "1", note: "Nothing is repriced automatically" },
    { label: "Approval", value: "Awaiting", note: "Limited to the feed change" },
  ],
  table: {
    title: "Source comparison",
    columns: ["Product", "Field", "Site", "Feed", "Seen in AI answer", "Result"],
    rows: [
      ["SKU-1042", "Price", "CAD 129.00", "CAD 139.00", "CAD 139.00", { status: "Mismatch", tone: "critical" }],
      ["SKU-1077", "Price", "CAD 89.00", "CAD 84.00", "Not captured", { status: "Mismatch", tone: "critical" }],
      ["SKU-1103", "Stock", "In stock", "Out of stock", "Not captured", { status: "Mismatch", tone: "critical" }],
      ["SKU-1120", "Returns", "30 days", "30 days", "30 days", { status: "Match", tone: "positive" }],
    ],
    note: "An AI shopping card is an observation. It is not proof of the product's price.",
  },
  rail: {
    title: "Next steps",
    items: [
      ["Read the site again", "Before changing anything"],
      ["Check sale schedules", "The feed may be waiting for an update"],
      ["Preview the change", "Product by product"],
      ["Keep the last revision", "So the feed can be restored"],
    ],
  },
  actions: ["Stage feed revision", "Request approval"],
  rule: "Price and stock are never set from an AI shopping answer.",
};

export const experimentDesign: ScreenSpec = {
  id: "experiment-design",
  title: "Experiment Design & Pre-Registration",
  description: "State what will be measured before anything changes.",
  gate: "G4",
  kpis: [
    { label: "Design", value: "Matched control", note: "Not randomized, so limits apply" },
    { label: "Estimand", value: "Defined", note: "Primary outcome and population" },
    { label: "Sample size", value: "In review", note: "Must be large enough" },
    { label: "Protocol", value: "Draft", note: "Locked before treatment starts" },
  ],
  table: {
    title: "Protocol",
    columns: ["Section", "Content", "State"],
    rows: [
      ["Population", "Product pages in the French store", { status: "Complete", tone: "positive" }],
      ["Baseline period", "Eight weeks, sale weeks excluded", { status: "Complete", tone: "positive" }],
      ["Primary outcome", "Qualified conversion rate", { status: "Complete", tone: "positive" }],
      ["Secondary outcome", "Observed AI citations", { status: "Complete", tone: "positive" }],
      ["Control and spillover", "Matched pages with no shared links", { status: "In review", tone: "info" }],
      ["Stopping rule", "Fixed end date and number of tests", { status: "In review", tone: "info" }],
    ],
  },
  rail: {
    title: "Validity review",
    items: [
      ["Other changes", "Anything else that could affect the result"],
      ["Trends before the test", "The groups must move together"],
      ["Consent and rights", "Checked before treatment"],
      ["Independent reviewer", "Signs before the plan is locked"],
    ],
  },
  actions: ["Validate design", "Request sign-off", "Pre-register"],
  rule: "A design that cannot identify an effect can never become proven revenue.",
};

export const outcomeLedger: ScreenSpec = {
  id: "outcome-ledger",
  title: "Outcome Ledger & Causal Evidence",
  description: "Results a finance team can inspect, with their uncertainty and limits.",
  gate: "G4",
  kpis: [
    { label: "Evidence quality", value: "Associational", note: "No causal effect identified" },
    { label: "Effect result", value: "Inconclusive", note: "The range includes zero" },
    { label: "Ledger record", value: "Verified", note: "Signed and permanent" },
    { label: "Revenue claim", value: "Withheld", note: "Cannot be called incremental" },
  ],
  visual: {
    kind: "interval",
    title: "Estimated effect with uncertainty",
    low: -1.6,
    high: 2.1,
    estimate: 0.2,
    min: -4,
    max: 4,
    unit: "percentage points",
    note: "The range includes zero, so the result is inconclusive. That is not the same as no effect.",
  },
  table: {
    title: "Ledger",
    columns: ["Study", "Evidence quality", "Effect result", "Range", "Released"],
    rows: [
      [
        "Product page facts",
        { status: "Associational", tone: "modeled" },
        { status: "Inconclusive", tone: "neutral" },
        "-1.6 to 2.1 points",
        "Dec 9, 2026",
      ],
      [
        "Support content",
        { status: "Not identifiable", tone: "neutral" },
        { status: "Not assessed", tone: "neutral" },
        "Not shown",
        "Nov 21, 2026",
      ],
    ],
    note: "Evidence quality and effect result are always shown as two separate labels.",
  },
  rail: {
    title: "Evidence pack",
    items: [
      ["Inputs and code", "Enough to repeat the analysis"],
      ["Claims not allowed", "Flagged for report writers"],
      ["Reviewer approval", "Required before release"],
      ["Restatements", "Earlier versions are kept"],
    ],
  },
  actions: ["Download evidence pack", "Request study review"],
  rule: "An inconclusive result is never reported as zero effect.",
};

export const reports: ScreenSpec = {
  id: "reports",
  title: "Evidence-Linked Executive Report Builder",
  description: "Reports with their coverage, caveats and distribution rights built in.",
  gate: "G4",
  kpis: [
    { label: "Report type", value: "Board", note: "Restricted by role" },
    { label: "Data cut", value: "Dec 17, 06:00", note: "UTC, repeatable snapshot" },
    { label: "Coverage", value: "Mixed", note: "Missing groups are listed" },
    { label: "Approval", value: "Required", note: "Distribution is controlled" },
  ],
  table: {
    title: "Report sections",
    columns: ["Section", "Evidence", "State"],
    rows: [
      ["Presence Index, coverage and caveats", "Score withheld, reasons included", { status: "Ready", tone: "positive" }],
      ["Organic, sponsored and commerce split", "Three separate counts", { status: "Ready", tone: "positive" }],
      ["Approved and pending actions", "2 pending", { status: "Ready", tone: "positive" }],
      ["Outcome evidence", "1 associational study", { status: "In review", tone: "info" }],
      ["Exclusions, rights and decisions", "1 blocked engine", { status: "Ready", tone: "positive" }],
    ],
  },
  rail: {
    title: "Export and distribution",
    items: [
      ["Language and currency", "Formatted for the audience"],
      ["Recipients", "From an approved list"],
      ["Written summary", "Reviewed by a person"],
      ["Formats", "DOCX, PDF and JSON where entitled"],
    ],
  },
  actions: ["Preview report", "Verify evidence", "Approve release"],
  rule: "If rights expire after drafting, the export is checked again and blocked or redacted.",
};

export const missions: ScreenSpec = {
  id: "ai-missions",
  title: "AI Mission Command & Safety Console",
  description: "What each AI agent is doing, with its limits, budget and controls.",
  gate: "G2",
  kpis: [
    { label: "Active missions", value: "3", note: "Each with a fixed scope" },
    { label: "Budget", value: "Within limit", note: "Metered per mission" },
    { label: "Safety events", value: "1 blocked", note: "Stopped by policy" },
    { label: "Paused", value: "1", note: "Nothing continues in the background" },
  ],
  table: {
    title: "Missions",
    columns: ["Mission", "Task", "Permission", "Region", "Ends", "State"],
    rows: [
      ["mission_1", "Diagnose warranty claim", "Read only", "US", "Dec 17, 18:00 UTC", { status: "Running", tone: "info" }],
      ["mission_2", "Plan eligible captures", "Eligible paths", "US", "Dec 17, 20:00 UTC", { status: "Running", tone: "info" }],
      ["mission_3", "Draft page correction", "Draft only", "US", "Dec 18, 06:00 UTC", { status: "Approval needed", tone: "caution" }],
      ["mission_4", "Read external page", "Read only", "US", "Stopped", { status: "Blocked by policy", tone: "critical" }],
      ["mission_5", "Compare sources", "Read only", "DE", "On hold", { status: "Paused", tone: "neutral" }],
    ],
    note: "Receipts show actions and evidence. Hidden model reasoning is never displayed.",
  },
  rail: {
    title: "Human controls",
    items: [
      ["Pause or stop", "Enforced on the server"],
      ["Withdraw tool access", "Ends the agent's permission"],
      ["Policy decisions", "Made by fixed rules, not by a model"],
      ["Self-approval", "An agent can never approve its own change"],
    ],
  },
  actions: ["Inspect receipts", "Stop mission", "Withdraw access"],
  rule: "Actions denied by policy are visible to authorized operators only.",
};

const billingKpis: ScreenSpec["kpis"] = [
  { label: "Plan", value: "Pilot", note: "Proposed" },
  { label: "Billing region", value: "In review", note: "Eligibility is being checked" },
  { label: "Permission", value: "Verified", note: "Owner or billing admin" },
  { label: "Budget", value: "Within limit", note: "Hard cap applies" },
];

const PAYMENT_RULE = "A payment never grants source rights or permission for an agent to act.";

export const missionSpend: ScreenSpec = {
  id: "mission-spend",
  title: "AI Mission Spend Controls",
  description: "What missions have used, what is reserved and the hard cap.",
  gate: "G2",
  kpis: billingKpis,
  visual: {
    kind: "spend",
    title: "Mission cost against the cap",
    parts: [
      { label: "Actual", amount: 18.4 },
      { label: "Reserved", amount: 10.6 },
    ],
    cap: 40,
    note: "Synthetic amounts that cannot be billed.",
  },
  table: {
    title: "Cost by mission",
    columns: ["Mission", "Actual", "Reserved", "State"],
    rows: [
      ["mission_1", "$7.20", "$2.80", { status: "Running", tone: "info" }],
      ["mission_2", "$9.60", "$4.40", { status: "Running", tone: "info" }],
      ["mission_3", "$1.60", "$3.40", { status: "Approval needed", tone: "caution" }],
    ],
  },
  rail: {
    title: "Safeguards",
    items: [
      ["Reserve first", "Cost is held before work starts"],
      ["Hard cap", "Applies whichever provider is used"],
      ["Overage", "Needs explicit consent"],
      ["Settlement", "Each receipt links to its mission"],
    ],
  },
  actions: ["Set cap", "Pause mission", "Inspect receipts"],
  rule: PAYMENT_RULE,
};

export const plans: ScreenSpec = {
  id: "plans",
  title: "Plans & Capacity",
  description: "What each proposed plan includes, and what still depends on rights.",
  gate: "G2",
  kpis: billingKpis,
  visual: {
    kind: "plans",
    title: "Proposed plans",
    plans: [
      { name: "Design Pilot", lines: ["1 brand", "2 markets", "200 prompts"] },
      { name: "Growth", lines: ["3 brands", "6 markets", "1,000 prompts"] },
      { name: "Enterprise", lines: ["By contract", "Regional controls", "Custom limits"] },
    ],
    note: "Plans and limits are proposals. Prices have not been approved, so none are shown.",
  },
  table: {
    title: "Design Pilot capacity",
    columns: ["Resource", "Included", "Used", "State"],
    rows: [
      ["Brands", "1", "1", { status: "At limit", tone: "caution" }],
      ["Markets", "2", "1", { status: "Available", tone: "positive" }],
      ["Prompts", "200", "200", { status: "At limit", tone: "caution" }],
    ],
    note: "A separate example. It does not match the brands and markets shown on other pages.",
  },
  rail: {
    title: "Before choosing a plan",
    items: [
      ["Exclusions and support", "Listed for every plan"],
      ["Surface and market access", "Still depends on source rights"],
      ["Region eligibility", "Blocked unless confirmed"],
      ["Tax", "Quoted with the contract"],
    ],
  },
  actions: ["Request proposal"],
  rule: PAYMENT_RULE,
};

export const usage: ScreenSpec = {
  id: "usage",
  title: "Usage & Credit Ledger",
  description: "Every unit used, held or returned, linked to the work behind it.",
  gate: "G2",
  kpis: billingKpis,
  table: {
    title: "Ledger",
    columns: ["Unit", "Quantity", "Source", "Recorded", "Status"],
    rows: [
      ["AI observation, F1", "124", "run_4182", "Dec 17, 2026", { status: "Settled", tone: "positive" }],
      ["Shared index cohort", "28", "Plan allowance", "Dec 17, 2026", { status: "Included", tone: "positive" }],
      ["Mission budget used", "$16.80", "mission_1, mission_2", "Dec 17, 2026", { status: "Actual", tone: "info" }],
      ["Pending reservation", "$3.40", "mission_3", "Dec 17, 2026", { status: "Held", tone: "caution" }],
      ["Credit correction", "-2", "run_4174", "Dec 16, 2026", { status: "Reversed", tone: "neutral" }],
    ],
    note: "Synthetic units, not customer usage.",
  },
  rail: {
    title: "Ledger rules",
    items: [
      ["Counted once", "A retry never charges twice"],
      ["Missing reconciliation", "Shown as missing, never as zero"],
      ["Credit expiry", "Listed before credits lapse"],
      ["Disputes", "Linked to the original record"],
    ],
  },
  actions: ["Download usage evidence", "Raise a dispute"],
  rule: "Missing reconciliation is shown as missing, never replaced by zero.",
};

export const entitlements: ScreenSpec = {
  id: "entitlements",
  title: "Plan & Entitlement Admin",
  description: "What this organization can use, and the reason for each limit.",
  gate: "G2",
  kpis: billingKpis,
  table: {
    title: "Capabilities",
    columns: ["Capability", "Market", "State", "Reason"],
    rows: [
      ["ChatGPT Search", "United States", { status: "Eligible", tone: "positive" }, "Synthetic grant in place"],
      ["Gemini app", "France", { status: "Conditional", tone: "caution" }, "Surface validation in progress"],
      ["Google AI Mode", "United States", { status: "Rights blocked", tone: "critical" }, "No active source grant"],
      ["Any surface", "United Arab Emirates", { status: "Unsupported", tone: "neutral" }, "No supported surface"],
      ["Edge delivery", "All", { status: "Approval needed", tone: "caution" }, "Exact change review"],
    ],
    note: "A subscription does not imply access.",
  },
  rail: {
    title: "Controls",
    items: [
      ["Organization and region", "Checked for every capability"],
      ["Self-service grants", "Not possible"],
      ["Overrides", "Always recorded"],
    ],
  },
  actions: ["Submit contract change", "Simulate allowance"],
  rule: "No one can grant their own organization an entitlement.",
};
