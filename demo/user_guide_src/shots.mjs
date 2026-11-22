// Every screenshot in the user guide: how to reach the screen, and what to highlight.
// Marks are numbered in order; the guide text (guide.py) explains each number.
const B = "Demo – Backup";
const G = "User guide – BrewCo";
const Q = "BrewCo Live Quality Check";
const T = "Tracker check W1 – Wave 2";
const W = "Weighting check";
const P = "Business tools check";

const card = (name) => ({ click: { css: `#panel-outputs button:has-text("${name}")` } });
const expand = { click: { role: "button", name: "Expand workspace" } };
const role = (r, name, extra = {}) => ({ role: r, name, ...extra });
const text = (t, extra = {}) => ({ text: t, ...extra });

export const SHOTS = [
  // ---------------------------------------------------------------- the workspace
  {
    id: "home",
    steps: [{ project: B }],
    marks: [
      { css: '[aria-label="Projects"]', pad: 2 },
      { placeholder: "Ask for trust by gender, a tab spec, or save a note" },
      role("button", "Attach file"),
      { css: '[aria-label="Workspace views"]', pad: 2 },
      { css: "#panel-outputs", pad: -2 },
    ],
  },
  {
    id: "rail",
    steps: [{ project: B }],
    marks: [
      role("button", "Create project", { side: "right" }),
      role("button", "Hide projects panel", { side: "right" }),
      text("600 rows · 120 variables"),
      { placeholder: "Filter variables" },
      role("button", "Quality dashboard"),
      role("button", /^Connectors\s*\d/),
      role("button", "Learned rules"),
      role("button", "Theme: System"),
    ],
  },
  {
    id: "chat",
    steps: [{ project: B }],
    marks: [
      text("Post the key takeaways to #research", { nth: 0, side: "right" }),
      text("Done as: Connected tool"),
      text("Not this?"),
      role("button", "Import the questionnaire as written"),
      role("button", "Send", { side: "right" }),
    ],
  },
  {
    id: "outputs",
    steps: [{ project: B }],
    marks: [
      { placeholder: "Filter outputs" },
      text("Survey design", { nth: 0 }),
      role("button", "Download DOCX for Home Coffee Machine Brand Health Study", { side: "right" }),
      text("Latest", { exact: true }),
      text("Analysis and reporting", { nth: 0 }),
    ],
  },
  {
    id: "dark",
    steps: [{ theme: "dark" }, { project: B }],
    marks: [role("button", "Theme: System")],
  },

  // ---------------------------------------------------------------- survey design
  {
    id: "questionnaire",
    steps: [{ project: B }, card("Home Coffee Machine Brand Health Study"), expand],
    marks: [
      role("button", "Preview survey"),
      role("button", "Program in Decipher"),
      role("button", "DOCX", { exact: true }),
      role("button", "Not helpful"),
      role("button", "Save", { exact: true, side: "right" }),
      role("button", "Add question", { side: "right" }),
      { label: "S1 text" },
      { label: "S1 programmer notes" },
      role("button", "Move up"),
    ],
  },

  // ---------------------------------------------------------------- the guide project (imported from Word)
  {
    id: "g_logic",
    viewport: { width: 1440, height: 1380 },
    steps: [{ project: G }, card("Home Coffee Machine Brand Health Study"), expand, { click: role("button", "Show in the file") }],
    marks: [text("Programming logic", { nth: 0 }), role("button", "Edit logic"), role("button", "Hide the file's text", { side: "right" }), { css: 'summary:has-text("programmer")' }],
  },
  {
    id: "g_logic_edit",
    steps: [{ project: G }, card("Home Coffee Machine Brand Health Study"), expand, { click: role("button", "Edit logic") }],
    marks: [role("button", "Done editing")],
  },
  {
    id: "g_preview",
    steps: [{ project: G }, card("Home Coffee Machine Brand Health Study"), expand, { click: role("button", "Preview survey") }, { wait: 1500 }],
    marks: [],
  },
  {
    id: "g_decipher",
    steps: [{ project: G }, card("Decipher: Home Coffee Machine Brand Health Study"), expand],
    marks: [{ css: '[aria-label="Decipher survey views"]', pad: 2 }, role("button", "Upload to Decipher"), role("button", "Keep XML only"), text("Download XML")],
  },
  {
    id: "g_todos",
    steps: [{ project: G }, card("Decipher: Home Coffee Machine Brand Health Study"), expand, { tab: "To-dos" }, { wait: 1200 }],
    marks: [{ css: '[aria-label="Which to-dos"]', pad: 2 }, { label: "Search to-dos" }, role("button", "Fix with AI", { nth: 1 }), role("button", "Mark done", { nth: 1 }), text("Select all", { nth: 0 })],
  },
  {
    id: "g_logic_test",
    steps: [{ project: G }, card("Decipher: Home Coffee Machine Brand Health Study"), expand, { tab: "Logic test" }, { click: role("button", "Run logic test") }, { wait: 2500 }],
    marks: [{ css: 'section[aria-label="Logic test"] select' }, role("button", "Run again"), text("of respondents match"), text("Screened out:"), text("How many saw each question")],
  },
  {
    id: "g_compare",
    steps: [
      { project: G },
      card("Decipher: Home Coffee Machine Brand Health Study"),
      expand,
      { tab: "Compare XML" },
      { upload: { target: { css: 'section[aria-label="Compare XML"] input[type=file]' }, file: process.env.GUIDE_REFERENCE } },
      { click: role("button", "Compare", { exact: true }) },
      { wait: 2500 },
    ],
    marks: [role("button", "Compare", { exact: true }), text("% match"), { css: '[aria-label="Which questions"]', pad: 2 }, { css: 'section[aria-label="Compare XML"] table' }],
  },

  // ---------------------------------------------------------------- fieldwork and data
  {
    id: "prolific",
    steps: [{ project: B }, card("Prolific: Home Coffee Machine Brand Health Study"), expand],
    marks: [text("Prolific · quoted"), text("Audience", { exact: true }), text("Quotas", { exact: true }), text("Sample size"), role("button", "Recalculate")],
  },
  {
    id: "synthetic",
    steps: [{ project: B }, card("Synthetic data: Home Coffee Machine Brand Health"), expand],
    marks: [role("button", "SPSS .sav", { exact: false }), text("Completes", { exact: true }), text("Personas", { exact: true })],
  },
  {
    id: "cleaning",
    steps: [{ project: B }, card("Fraud recommendation"), expand],
    marks: [text("Remove", { exact: true }), text("Review", { exact: true }), text("Keep", { exact: true }), text("Rules", { exact: true }), role("button", "Excel", { exact: true })],
  },
  {
    id: "live_setup",
    steps: [{ project: Q }, { tab: "Live quality" }, expand],
    marks: [
      text("Add tracking when this survey is programmed in Decipher"),
      role("button", "Upload a Decipher XML", { side: "right" }),
      text("Share this survey link"),
      role("button", "Edit rules", { side: "right" }),
    ],
  },
  {
    id: "live_results",
    steps: [{ project: Q }, { tab: "Live quality" }, expand, { scroll: text("Behaviour verdict", { nth: 0 }) }],
    marks: [text("Started", { exact: true }), text("Flagged", { exact: true }), text("Bot-like", { exact: true, nth: 0 }), text("Flags", { exact: true })],
  },
  {
    id: "field_pull",
    steps: [{ project: Q }, { tab: "Fieldwork" }, expand],
    marks: [
      text("Decipher survey path", { exact: true }),
      text("Pull automatically", { exact: true }),
      text("Check after", { exact: true }),
      text("Load completes as the project dataset when they change"),
      role("button", "Pull now"),
      text("Last pull", { exact: false, nth: 0 }),
    ],
  },
  {
    id: "field_status",
    steps: [{ project: Q }, { tab: "Fieldwork" }, expand, { scrollBy: ["#panel-field", 330] }],
    marks: [
      text("First-completes check", { exact: true }),
      text("Completes", { exact: true, nth: 0 }),
      text("Incidence", { exact: true, nth: 0 }),
      text("Interview length (median)"),
      text("Drop-off", { exact: true }),
      text("Checks on the latest pull"),
    ],
  },
  {
    id: "field_detail",
    steps: [{ project: Q }, { tab: "Fieldwork" }, expand, { scroll: text("Completes by day") }],
    marks: [
      text("Quota fill", { exact: true }),
      role("button", "Add cell"),
      text("Where people stop"),
      text("Completes by day"),
      role("button", "Save targets"),
    ],
  },
  {
    id: "quality_dashboard",
    steps: [{ project: Q }, { tab: "Live quality" }, { click: role("button", "Open dashboard") }, { wait: 5000 }],
    marks: [{ placeholder: "Find a survey" }, text("All surveys", { exact: true }), text("Starts over time"), text("Why respondents were flagged"), role("link", "Export CSV", { side: "right" })],
  },

  // ---------------------------------------------------------------- tables and weighting
  {
    id: "tabspec",
    steps: [{ project: B }, card("Tab specification"), expand],
    marks: [text("Sort by title"), text("Insert table"), text("Variable", { exact: true }), role("button", "Excel", { exact: true }), role("button", "Save", { exact: true, side: "right" })],
  },
  {
    id: "tabbook",
    steps: [{ project: B }, card("Tab book"), expand],
    marks: [text("Search tables"), role("button", "Excel", { exact: true })],
  },
  {
    id: "crosstab",
    steps: [{ project: B }, card("Q18 by S6"), expand],
    marks: [role("button", "Excel", { exact: true }), role("button", "Chart image"), text("Charts (1)")],
  },
  {
    id: "weighting",
    steps: [{ project: W }, { tab: "Weighting" }, expand],
    marks: [
      text("Who the survey represents"),
      text("Variables to weight on"),
      role("button", "Research census targets"),
      role("button", "Enter targets myself"),
      text("Target %", { nth: 0 }),
      role("button", "Rebuild weight", { side: "right" }),
    ],
  },

  // ---------------------------------------------------------------- analysis and reporting
  {
    id: "analysis",
    steps: [{ project: B }, card("Run a key driver analysis"), expand],
    marks: [role("button", "Workbook"), role("button", "Script"), text("Charts (1)"), text("Driver importance", { nth: 0 }), text("Quality checks", { nth: 0 })],
  },
  {
    id: "codeframe",
    steps: [{ project: B }, card("Codeframe Q27 (AutoCoder)"), expand],
    marks: [role("button", "Add code"), text("Label", { exact: true, nth: 0 }), text("Include examples", { nth: 0 }), text("Parent net", { nth: 0 })],
  },
  {
    id: "coding",
    steps: [{ project: B }, card("Coding Q27 (AutoCoder)"), expand],
    marks: [text("Coded by", { nth: 0 }), text("Download Coding workbook"), text("Charts (2)")],
  },
  {
    id: "report_plan",
    steps: [{ project: B }, card("Report plan: Home Coffee Machine Brand Health"), expand],
    marks: [text("Fitted to data"), { label: "Skip data cleaning" }, role("button", "Update with data"), role("button", "Generate report"), text("Objectives the deck must answer")],
  },
  {
    id: "report",
    steps: [{ project: B }, card("Report: Home Coffee Machine Brand Health"), expand],
    marks: [role("button", "PowerPoint", { exact: true }), text("Charts are native PowerPoint charts", { nth: 0 })],
  },

  // ---------------------------------------------------------------- study tools
  {
    id: "tracking",
    steps: [
      { project: T },
      { tab: "Study tools" },
      expand,
      { click: { css: 'section[aria-label="Tracking"] label:has-text("Brand bought most") input' } },
      { click: role("button", "Trend") },
      { wait: 1500 },
    ],
    marks: [text("Waves in this study"), role("button", "Start wave 3", { side: "right" }), text("Changes since the previous wave"), text("Trend tables", { exact: true }), text("Brand bought most", { nth: 1 })],
  },
  {
    id: "languages",
    steps: [{ project: T }, { tab: "Study tools" }, expand, { tab: "Languages" }, { click: { css: 'section[aria-label="Languages"] button:has-text("German (Germany)")' } }],
    marks: [{ placeholder: "Language (market), e.g. German (Germany)" }, role("button", "Add and translate", { side: "right" }), text("German (Germany)", { exact: true }), role("button", "DOCX", { exact: true }), role("button", "Sign off", { side: "right" }), { label: "Translation of Q1.text" }],
  },
  {
    id: "segments",
    viewport: { width: 1440, height: 1250 },
    steps: [{ project: T }, { tab: "Study tools" }, expand, { tab: "Segments" }, { wait: 1200 }],
    marks: [text("Segmentation variables"), { label: "Fewest segments" }, { css: 'section[aria-label="Segments"] button:has-text("Compare solutions")' }, text("Recommended", { exact: true }), { label: "Name of segment 1" }, role("button", "Typing tool (Excel)"), role("button", "Add segments to the data")],
  },

  // ---------------------------------------------------------------- project and client
  {
    id: "proj_proposal",
    viewport: { width: 1440, height: 1000 },
    steps: [{ project: P }, { tab: "Project" }, expand],
    marks: [
      text("from questionnaire", { nth: 0 }),
      { label: "Markets, comma-separated" },
      text("Questionnaire design", { exact: true, nth: 0 }),
      text("Rate card (per hour)"),
      role("button", "Word document"),
      text("Accepted by Jordan"),
    ],
  },
  {
    id: "proj_proposal_result",
    viewport: { width: 1440, height: 1000 },
    steps: [{ project: P }, { tab: "Project" }, expand, { scroll: text("Assumptions", { exact: true }) }],
    marks: [
      { css: 'section[aria-label="Proposal"] h3:has-text("Price")' },
      text("Hours by task"),
      { css: 'section[aria-label="Proposal"] h3:has-text("Timeline")' },
      { css: 'section[aria-label="Proposal"] td span:has-text("Client")' },
      { css: 'section[aria-label="Proposal"] h3:has-text("Assumptions")' },
    ],
  },
  {
    id: "proj_signoff",
    steps: [
      { project: P },
      { tab: "Project" },
      expand,
      { tab: "Sign-off" },
      { click: { css: 'section[aria-label="Sign-off"] li > button:has-text("Questionnaire")' } },
    ],
    marks: [
      text("Signed off", { exact: true }),
      { label: "Reviewer" },
      { css: 'section[aria-label="Sign-off"] button:has-text("Ask again")' },
      text("Comments", { exact: true }),
      { label: "Comment", exact: true },
      text("Not built yet", { nth: 0 }),
    ],
  },
  {
    id: "proj_delivery",
    steps: [{ project: P }, { tab: "Project" }, expand, { tab: "Data delivery" }, { wait: 1200 }],
    marks: [
      text("Always removed"),
      text("Ids that could link back to a person"),
      text("Redacted inside text answers"),
      { label: "Recipient", exact: true },
      role("button", "Deliver data"),
      text("Delivery log"),
    ],
  },

  // ---------------------------------------------------------------- around the app
  {
    id: "connectors",
    steps: [{ project: B }, { click: role("button", /^Connectors\s*\d/) }],
    marks: [text("Needs admin setup", { nth: 0 }), role("button", "Setup steps"), text("Connected", { exact: true, nth: 0 }), role("button", "Test", { exact: true }), text("Try in chat:", { nth: 0 })],
  },
  {
    id: "learned_rules",
    steps: [{ project: B }, { click: role("button", "Learned rules") }],
    marks: [role("tab", "Rules"), role("tab", "Progress"), { label: "Search rules" }, text("Learned from this part of a file:", { nth: 0 }), role("button", "Switch off", { side: "right" })],
  },
  {
    id: "learned_progress",
    steps: [{ project: B }, { click: role("button", "Learned rules") }, { click: role("tab", "Progress") }],
    marks: [],
  },
];

// Screens about one panel hide the projects panel and use a narrower window, so the
// panel fills the picture and its text is larger on the page.
const WHOLE_SCREEN = new Set(["home", "rail", "chat", "outputs", "dark", "connectors", "learned_rules", "learned_progress", "quality_dashboard"]);
for (const shot of SHOTS) {
  if (WHOLE_SCREEN.has(shot.id)) continue;
  shot.steps.splice(1, 0, { click: role("button", "Hide projects panel") });
  shot.viewport = { width: 1200, height: shot.viewport?.height ?? 860 };
}
