import { RECOMMENDATIONS } from "../recommendations";
import type { ScreenSpec } from "@/features/screens/types";

export const authorityGraph: ScreenSpec = {
  id: "authority-graph",
  title: "Authority & Brand Truth Graph",
  description: "How sources, claims and the brand's own facts relate, including where they disagree.",
  gate: "G2",
  kpis: [
    { label: "Source families", value: "6 eligible", note: "Reviews, video, forums and more" },
    { label: "Conflicting facts", value: "3 proposed", note: "Need an approved brand fact" },
    { label: "Source rights", value: "Partial", note: "Some sources are masked" },
    { label: "Authority model", value: "v2 reviewed", note: "Popularity alone is not authority" },
  ],
  table: {
    title: "Claims and sources",
    columns: ["From", "Relationship", "To", "Evidence", "Last seen", "Review"],
    rows: [
      ["Example Brand", "makes", "Example Product", "ev_1182", "Dec 15, 2026", { status: "Accepted", tone: "positive" }],
      ["Publisher A", "states", "12-month warranty", "ev_1190", "Dec 14, 2026", { status: "Contested", tone: "caution" }],
      ["Publisher B", "states", "24-month warranty", "ev_1191", "Dec 12, 2026", { status: "Accepted", tone: "positive" }],
      ["Example Product", "works with", "Accessory range", "ev_1204", "Nov 30, 2026", { status: "Contested", tone: "caution" }],
      ["Masked source", "mentions", "Example Brand", "Hidden", "Dec 2, 2026", { status: "Rights limited", tone: "neutral" }],
    ],
    note: "This list is the accessible form of the graph. The visual graph is part of a later milestone.",
  },
  rail: {
    title: "Conflict investigation",
    items: [
      ["Supporting and opposing facts", "Shown together, never averaged"],
      ["Country and language", "Where each fact applies"],
      ["Owner decision", "Open or resolved"],
      ["Third-party corrections", "Handled as an external action proposal only"],
    ],
  },
  actions: ["Open claim timeline", "Propose correction brief"],
  rule: "Links with low confidence are hidden, and private brand facts are never shared.",
};

export const agentTraffic: ScreenSpec = {
  id: "agent-traffic",
  title: "Verified Agent Traffic Console",
  description: "AI agent requests to owned sites, how each agent was verified, and what the logs miss.",
  gate: "G2",
  kpis: [
    { label: "Verified requests", value: "51,913", note: "First-party logs, last 28 days" },
    { label: "Unverified agents", value: "8,904", note: "Counted separately" },
    { label: "Log completeness", value: "Partial", note: "2 days missing" },
    { label: "Retrieval errors", value: "412", note: "Verified agents only" },
  ],
  visual: {
    kind: "hourly",
    title: "Verified requests by hour, Dec 16",
    values: [62, 57, 53, 50, 54, 66, 77, 88, 95, 100, 104, 108, 106, null, null, 103, 105, 102, 95, 88, 84, 79, 73, 67],
    note: "Hours are in UTC. Hatched hours had no log delivery.",
  },
  table: {
    title: "Requests by agent family",
    columns: ["Agent family", "Purpose", "Verification", "Requests", "Succeeded", "Status"],
    rows: [
      ["Search index agent", "Indexing", "Signed request", "21,443", "99.6%", { status: "Healthy", tone: "positive" }],
      ["Retrieval agent", "Retrieval", "Published IP range", "17,205", "98.1%", { status: "Errors found", tone: "caution" }],
      ["Training agent", "Training", "Published IP range", "9,120", "100%", { status: "Healthy", tone: "positive" }],
      ["Delegated browsing agent", "Browsing", "Signed request", "4,145", "100%", { status: "Healthy", tone: "positive" }],
      ["Claimed agent", "Unknown", "Failed", "8,904", "Not reported", { status: "Excluded", tone: "neutral" }],
    ],
  },
  rail: {
    title: "Log quality",
    items: [
      ["Log grant", "Scope and expiry of the CDN connection"],
      ["Sampling and delay", "Shown beside every count"],
      ["Missing periods", "Listed, never filled in"],
      ["Sensitive addresses", "Query strings are masked"],
    ],
  },
  actions: ["Investigate errors", "Export masked sample"],
  rule: "Agents that fail verification are excluded, and missing logs are disclosed.",
};

export const retrievalFailures: ScreenSpec = {
  id: "retrieval-failures",
  title: "Retrieval Failure Investigator",
  description: "Why verified agents could not read a page, and repairs that can be tested.",
  gate: "G2",
  kpis: [
    { label: "Path status", value: "Degraded", note: "Verified retrieval traffic" },
    { label: "Site response", value: "403", note: "Sampled requests" },
    { label: "Content read", value: "Unknown", note: "Not inferred from a response code" },
    { label: "Change type", value: "Site change", note: "Owned asset only" },
  ],
  table: {
    title: "Request and page checks",
    columns: ["Check", "Finding", "Evidence", "Result"],
    rows: [
      ["Site ownership", "/product/example is on a verified site", "own_014", { status: "Passed", tone: "positive" }],
      ["Agent identity", "Published IP range matched", "log_7731", { status: "Passed", tone: "positive" }],
      ["Site response", "403 returned by a firewall rule", "log_7731", { status: "Failed", tone: "critical" }],
      ["Robots and headers", "Retrieval is permitted", "hdr_220", { status: "Passed", tone: "positive" }],
      ["Structured content", "Matches the visible page", "par_118", { status: "Passed", tone: "positive" }],
      ["Likely cause", "Firewall rule is too broad", "Hypothesis", { status: "Not validated", tone: "modeled" }],
    ],
  },
  rail: {
    title: "Policy and test plan",
    items: [
      ["Exact change preview", "The firewall rule before and after"],
      ["Region policy", "Checked before the proposal is sent"],
      ["Safe test", "A synthetic request, not live traffic"],
      ["Rollback owner", "Named before approval"],
    ],
  },
  actions: ["Send repair to Approvals"],
  rule: "Third-party access rules and site security are never bypassed.",
};

export const opportunities: ScreenSpec = {
  id: "opportunities",
  title: "Opportunity & Action Workbench",
  description: "Findings ranked by evidence, each with a safe next step.",
  gate: "G2",
  kpis: [
    { label: "Open opportunities", value: String(RECOMMENDATIONS.length), note: "Proposals, not guaranteed gains" },
    { label: "Evidence grade", value: "Mixed", note: "Evidence against is shown too" },
    { label: "Site changes", value: `${RECOMMENDATIONS.filter((r) => r.route === "A1").length} proposed`, note: "Customer-owned and reversible" },
    { label: "External action proposals", value: `${RECOMMENDATIONS.filter((r) => r.route === "A2").length} separate`, note: "Opt-in only" },
  ],
  table: {
    title: "Findings",
    columns: ["Finding", "Evidence", "Grade", "Next step", "State"],
    rows: RECOMMENDATIONS.map((r) => [
      r.finding,
      `${r.evidenceCount} ${r.evidenceUnit}`,
      r.priority.evidence,
      { A1: "Site change", A2: "External action proposal", INVESTIGATE: "Investigate first" }[r.route],
      { status: r.state, tone: r.state === "Awaiting review" ? "info" : "neutral" },
    ]),
  },
  rail: {
    title: "Evidence and cost",
    items: [
      ["Finding and counterpoint", "Both shown before any action"],
      ["Method and limits", "How the finding was made"],
      ["Estimated effort and credits", "Shown before a proposal is created"],
      ["Approval owner", "Who must review the change"],
    ],
  },
  actions: ["Inspect proof", "Propose change"],
  rule: "Nothing can be proposed without evidence and rights.",
};

export const approvals: ScreenSpec = {
  id: "approvals",
  title: "A1 Exact-Diff Approval Center",
  description: "Approve one exact change to one asset, with a way to undo it.",
  gate: "G3",
  kpis: [
    { label: "Awaiting review", value: "2", note: "Nothing is published before approval" },
    { label: "Change fingerprint", value: "SHA-256", note: "Covers every changed byte" },
    { label: "Extra sign-in", value: "Required", note: "For the approver" },
    { label: "Approver", value: "Independent", note: "Not the person who proposed it" },
  ],
  visual: {
    kind: "diff",
    title: "Proposed change chg_017",
    before: ["Warranty: 12 months", "Source: truth_record_v7", "Asset: /knowledge/example", "Price: not stated"],
    after: ["Warranty: 24 months", "Source: truth_record_v8", "Asset: /knowledge/example", "Price: not stated"],
    note: "Approval covers this exact text. Any later edit cancels it.",
  },
  table: {
    title: "Approval queue",
    columns: ["Change", "Asset", "Environment", "Proposed by", "Expires", "State"],
    rows: [
      ["chg_017", "/knowledge/example", "Staging", "Content operator", "Dec 20, 2026", { status: "Awaiting review", tone: "info" }],
      ["chg_018", "Firewall rule 22", "Staging", "Site operator", "Dec 19, 2026", { status: "Awaiting review", tone: "info" }],
      ["chg_015", "/support/returns", "Staging", "Content operator", "Dec 12, 2026", { status: "Expired", tone: "neutral" }],
    ],
  },
  rail: {
    title: "Required for approval",
    items: [
      ["Separate people", "The proposer cannot approve the change"],
      ["Valid grant and rights", "Checked again at approval"],
      ["Matching revision", "The asset has not changed since the preview"],
      ["Rollback plan", "Tested before the change runs"],
    ],
  },
  actions: ["Approve exact change", "Reject"],
  rule: "An expired approval, changed fingerprint or lapsed grant blocks the change.",
};

export const deployments: ScreenSpec = {
  id: "deployments",
  title: "Deployment Verification & Rollback",
  description: "What was changed, how it was checked and how to undo it.",
  gate: "G3",
  kpis: [
    { label: "Deployment", value: "Verifying", note: "Not assumed successful" },
    { label: "Site match", value: "Passed", note: "Sampled, independent check" },
    { label: "User impact", value: "Monitored", note: "No outcome is promised" },
    { label: "Rollback", value: "Ready", note: "Needs authority" },
  ],
  table: {
    title: "Event timeline",
    columns: ["Event", "Asset", "Time", "Receipt", "Result"],
    rows: [
      ["Exact change approved", "/support/shipping", "Dec 10, 09:12 UTC", "rcp_301", { status: "Recorded", tone: "positive" }],
      ["Change applied", "/support/shipping", "Dec 10, 09:14 UTC", "rcp_302", { status: "Recorded", tone: "positive" }],
      ["Page read back", "/support/shipping", "Dec 10, 09:15 UTC", "rcp_303", { status: "Matches", tone: "positive" }],
      ["Error rate check", "/support/shipping", "Dec 10, 09:45 UTC", "Pending", { status: "Verifying", tone: "info" }],
      ["Connector did not confirm", "/support/contact", "Dec 8, 14:02 UTC", "None", { status: "Outcome unknown", tone: "caution" }],
    ],
    note: "An unknown outcome must be checked against the live site. It is never recorded as a success.",
  },
  rail: {
    title: "Recovery",
    items: [
      ["Owner and permission", "Who may run or undo the change"],
      ["Current revision", "Read from the live site"],
      ["Rollback trigger", "What causes a stop"],
      ["Receipt", "A permanent record that can be exported"],
    ],
  },
  actions: ["Verify deployment", "Start rollback", "View receipt"],
  rule: "An unknown result is never declared a success.",
};
