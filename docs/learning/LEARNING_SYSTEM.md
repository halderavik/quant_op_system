# How Quant OS learns from the people who use it

*Created by Avik Halder, b<sup>3</sup>Intelligence.*

This document covers only the learning part of the system: how every edit, follow-up,
rating and download becomes a signal, and how that signal changes what the agents do
next time. The full technical reference (mechanism, memory architecture and
optimisation, maths, failure handling and known gaps) is
[learning_maths.tex](learning_maths.tex), compiled as [learning_maths.pdf](learning_maths.pdf).

---

## 1. The idea in one paragraph

Every time an agent drafts something (a questionnaire, a report plan, a codeframe, an
analysis), a researcher reacts to it. They accept it, edit it, ask for it again, rate it,
or download it. The system measures **how much correcting each draft needed** and treats
that as the cost of the draft. It then learns, in four layers of increasing strength,
to produce drafts that need less correcting:

1. **Learned rules:** short written lessons distilled from corrections and given to the
   agent in later prompts.
2. **Bandits:** a statistical choice of which rules (and, optionally, which model) each
   agent gets, favouring whatever has needed fewer corrections.
3. **Fine-tuning data:** pairs of "what the agent wrote" and "what the person kept",
   exported in OpenAI's training formats.
4. **Measurement and safety:** replay tests, attribution and automatic retirement, which
   check that each change really helps and undo changes that do not.

Nothing in this loop changes analysis results by itself, and nothing is sent to a model
provider for training unless a person downloads a file and does that themselves.

---

## 2. Is this reinforcement learning?

In the strict sense it is a **contextual bandit with human preference data**, which is
the part of reinforcement learning that fits this product:

| RL idea | In Quant OS |
|---|---|
| Agent / policy | An AI agent (questionnaire writer, report planner, …) plus the rules, model and prompt it was given |
| Action | One draft it produces |
| Context (state) | The project, the brief, the study type, the existing artifacts |
| Reward | `1 − correction cost`, measured from what people did to the draft |
| Episode | One draft and every human change to it until the next agent draft |
| Exploration | Thompson sampling over rules and models |
| Policy improvement | New rules, rule selection, model selection, and (later) fine-tuned models |

Each draft is treated as a **one-step episode**: the reward arrives when people finish
reacting to that draft. We do not model long chains of actions with delayed rewards,
because a researcher judges each deliverable on its own. That makes the problem a bandit
problem, which needs far less data than full RL and gives answers we can explain.

---

## 3. The loop

```mermaid
flowchart LR
    A[Agent drafts] --> B[Provenance:<br/>which rules, model,<br/>prompt version]
    B --> C[People react:<br/>edit · follow-up ·<br/>rate · download]
    C --> D[Correction cost<br/>per draft]
    D --> E[Rule writer distils<br/>corrections into rules]
    D --> F[Attribution:<br/>cost with vs without<br/>each rule]
    D --> G[Bandit posteriors<br/>for rules and models]
    D --> H[Fine-tuning<br/>examples SFT / DPO]
    E --> I[Next task's prompt]
    F --> I
    G --> I
    F -->|clearly hurts| J[Rule retired]
    H -.->|a person decides| K[Fine-tuned model]
    K -.-> A
    I --> A
```

---

## 4. The signal: correction cost

Every draft gets a **correction cost** between 0 (accepted exactly as written) and 1
(effectively rewritten). It adds up three things:

| Part | How it is measured | Weight |
|---|---|---|
| **Edit share** | The share of the draft's content a person changed before the next agent draft. Text and lists get partial credit for partial changes. | 0 to 1 |
| **Follow-ups** | Each time someone asked the agent to redo this work in chat, or ran a follow-up analysis on mostly the same variables (half or more in common) | 0.25 each |
| **"Not helpful" rating** | A thumbs-down on the draft | 0.5 |

`correction cost = min(1, edit share + 0.25 × follow-ups + 0.5 × not helpful)`
and `reward = 1 − correction cost`.

A few details matter:

- **Edits are compared item by item, not by position.** Questions, variables and codes
  are matched by their id, so inserting one question near the top counts as one change,
  not as a change to every question after it.
- **Empty values are treated the same.** `null`, `[]`, `""` and `false` all count as "not
  set", so a draft is not penalised for formatting differences that mean nothing.
- **Silence is not approval.** A draft that nobody edited, rated, followed up or
  downloaded is **unobserved** and is left out of every average. Only drafts with some
  human reaction count. A download with no edits counts as "accepted as is".
- **A new analysis is not a correction.** A follow-up analysis on different variables is
  new work. Only a redo of the same analysis adds cost.

You can see the cost per agent on **Lessons → Progress → Every agent**.

---

## 5. Provenance: knowing what produced each draft

Without knowing what produced a draft we could not learn from its reward. So when an
agent saves a draft, the system also records:

- each model call made for the task: agent name, model, whether it was a cached or
  backup answer, and a hash of the prompt;
- which learned rules and programming lessons were in its prompt;
- which rules were relevant but **held back** by the bandit;
- any bandit decisions, such as which model was chosen;
- a short **policy key** summarising all of the above, so drafts made the same way can be
  grouped.

This is stored once per revision (`revision_provenance` table) and is visible through
`GET /api/artifacts/{id}/provenance`.

---

## 6. Layer 1: learned rules

### 6.1 Where rules come from

There are two sources:

- **Survey programming lessons** (the original layer). When someone fixes the routing,
  display logic or extraction of a programmed survey, the difference is turned into a
  lesson for the programming planner. A reason given with a thumbs up or down on the
  **Decipher survey** becomes a programming lesson too, not an agent rule. Because it is
  about the whole survey rather than one question, it is offered with every batch of
  questions the planner works on.
- **Agent rules** (all other agents). When a person edits an agent's draft, or asks for
  it to be redone, the **rule writer** reads the change and writes zero or more short
  rules: *"When X, do Y."* A rating with a reason counts too: both thumbs ask why, and a
  thumbs-down reason says what to change while a thumbs-up reason says what to keep
  doing. A thumbs up that only says "good" teaches nothing.

The rule writer is told to **skip one-offs and content requests**. "Add a question about
price" is a request, not a lesson. "Always include an attention check in surveys longer
than 15 minutes" is a lesson.

### 6.2 How rules grow and merge

- **Duplicates merge.** A new rule that shares 60% or more of its meaningful words with
  an existing rule for the same agent adds support to that rule instead of creating a
  new one.
- **Scope widens with evidence.** A rule starts in the **project** where it was learned.
  Once corrections from **2 projects** back it, it applies to every project of the same
  **study type**. Once **3 projects** back it, it becomes a **house** rule used
  everywhere. A rule the writer marks as client- or study-specific never leaves its
  project.
- **Only relevant rules are used.** For each model call, rules are ranked by how many
  words they share with the call's prompt, plus a small boost for well-supported rules.
  At most 8 are given to the agent.

### 6.3 Attribution and automatic retirement

Every 10 minutes at most (when a task starts), the system measures each rule:

- **with:** mean correction cost of observed drafts whose prompt contained the rule;
- **without:**
  - once the bandit has **held the rule back** on at least 5 reviewed drafts where it
    was relevant, those drafts are the comparison. That makes it a fair, randomised
    test: the same kind of work, with the rule left out by chance;
  - until then, all observed drafts of the same kind made after the rule existed that
    did not use it. This is a rougher comparison, because it includes work the rule
    wasn't even relevant to.

`delta = cost with − cost without`. A negative delta means the rule is saving corrections.

A learned rule is **retired automatically** when it has at least 5 drafts on each side,
and the system is **at least 90% sure** that it costs more than 5 points of correction
per draft. "Sure" is measured with the same statistics the bandit uses, so it accounts
for how many drafts there are: a 10-point gap over 5 drafts is only about a coin flip
(not retired), while a gap that holds up over dozens of drafts is retired. Each rule
card shows that percentage when a rule seems to hurt, and the reason is written on the
rule when it is retired. People can also turn any rule off or back on in **Lessons →
Other agents**.

Before that point the bandit is already showing a doubtful rule less often (section 7),
so being strict about permanent retirement costs little.

Rules that save corrections (negative delta) get a ranking bonus, so they are chosen
first when there are more than 8 relevant rules.

---

## 7. Layer 2: bandits

Attribution decides whether a rule should exist at all. Bandits decide **how often** to
use each rule while the evidence is still coming in.

### 7.1 Which rules an agent sees

For every relevant rule, on every call, the system draws two random numbers:

- one from the rule's **reward distribution**: its record on drafts that used it,
  starting from a prior a little better than the agent's own record (people asked for
  this rule, so it starts with the benefit of the doubt);
- one from the agent's **baseline distribution**: its record without the rule.

The rule is shown if its draw is higher. This is **Thompson sampling**: a rule is shown
about as often as the evidence says it is the better choice. Measured on the code
(baseline: 70 drafts at 16% cost):

| Rule's record | Chance it is shown |
|---|---|
| Brand new, no data on either side | about 46% |
| Brand new, agent's baseline known | about 66% |
| 10 drafts at 8% cost (helps) | about 79% |
| 30 drafts at 8% cost (helps) | about 87% |
| 10 drafts at 30% cost (hurts) | about 22% |
| 30 drafts at 30% cost (hurts) | about 8% |

So a rule that hurts fades out quickly, long before it qualifies for retirement, while
the drafts without it keep the comparison honest. Held-back rules are recorded in
provenance.

### 7.2 Which model an agent uses (optional)

If `MODEL_CANDIDATES` lists two or more models for a role, for example

```
MODEL_CANDIDATES=analysis=gpt-6.1-sol|claude-opus-5-5
```

then each task draws once from each candidate's reward distribution and uses the
winner for the whole task. Over time the model that people correct least is chosen
most. The list is empty by default, so models never change unless you set it.

### 7.3 What is never explored

Cleaning thresholds, significance levels, weighting targets and other analysis settings
are **never** chosen by a bandit. Varying them between studies would silently change
which respondents are removed and which differences are reported. Bandits only choose
things a person reviews anyway.

### 7.4 A bandit designed for this feedback (studied, not used yet)

The bandit above credits a draft's whole correction cost to every rule shown on it.
**Footprint Thompson sampling** (`app/learning/footprint.py`) instead judges each rule
on the part of the draft it is about: a rule on answer lists by the corrections to answer
lists. It also uses the measured spread of costs rather than a worst case, a prior shared
by the rules of a stage and scope, and rating reasons that blame or credit a rule shown.

In a simulation fitted to the stored drafts (`scripts/bandit_simulation.py`), it left
32% less avoidable correction cost than today's bandit after 4,000 drafts and 72% less
over the second half of 20,000. It beat every general-purpose method tried, and it
decides faster. It did **not** help when rules change parts of the draft outside their
footprint, so footprints would have to be confirmed by people. It is not wired into the
app. The maths paper (section "Footprint Thompson sampling") has the proofs, the
simulation, and what using it would take.

---

## 8. Layer 3: fine-tuning data

Rules change what the agent is told. Fine-tuning changes the model itself. This layer
prepares the data and stops there.

- **What is kept.** With `LEARNING_STORE_PROMPTS=true`, model calls of five brief-level
  agents are stored with their output: questionnaire, report planner, report writer,
  translator and sample specialist. These see briefs, questionnaires and aggregate
  results, never respondent-level answers. Emails and phone numbers are masked first, and
  projects that opted out of learning are never kept.
- **SFT examples** (supervised fine-tuning): the agent's prompt, paired with the version
  the person kept. If they kept the draft unchanged, the draft is the answer. If they
  edited it, their final version is the answer.
- **DPO pairs** (direct preference optimisation): the same prompt, with the person's final
  version marked as preferred over the agent's draft. Only edited drafts make pairs.
- **Filters.**
  - An example is skipped when the saved artifact's top-level fields differ too much
    (less than 80% in common) from what the model returned, so the model is not taught
    a format it never writes.
  - It is also skipped when an automatic check scores the person's version below the
    draft. There are checks for questionnaires (routing and structure errors),
    translations (every segment translated, with placeholders, tags and numbers kept
    exactly) and report plans (every objective answered by a slide, references that
    resolve, coverage explained). Written reports, codeframes and sample plans have no
    check yet.
- **Readiness.** **Lessons → Progress → Fine-tuning data** shows counts per agent and
  download links. About **50 examples** per agent are recommended before a fine-tune is
  worth trying.

Nothing is uploaded. Submitting a fine-tuning job sends data to the provider and costs
money, so a person does it.

---

## 9. Measuring that it really improves

### 9.1 Correction cost over time

The headline number is **mean correction cost per agent**, on observed drafts only. If
learning works, it falls. Grouping the same numbers by policy key shows which set-up
(rules, model) produced which cost.

### 9.2 Replay benchmark (survey programming)

Past programming plans that a person went on to accept are a fixed test set. The
benchmark re-runs the programming planner on the original questionnaire under a chosen
policy, then counts how many logic corrections a person would still have to make to
reach the accepted version.

- **Fixed split.** One in five cases (chosen by a hash of the artifact id) is kept for
  tuning; the rest are held out. Policies are compared on the holdout set.
- **No leakage.** A case never sees rules learned from its own project. Otherwise the
  test would reward the system for remembering the answer.
- **Policies.**
  - `current`: all active lessons.
  - `no_lessons`: nothing learned.
  - Comparing the two shows what learning has added. Comparing two runs case by case
    shows which cases got better or worse.

Replay needs past programming plans in the database. There are none yet, so it will
start producing results once surveys are programmed through the planner.

### 9.3 Attribution (all agents)

The with-versus-without comparison in section 6.3 is the per-rule measurement. Bandits
make it better over time: the drafts where they hold a relevant rule back become a
randomised comparison group, which replaces the rougher one once there are 5 of them.

---

## 10. Safety guards

| Risk | Guard |
|---|---|
| One person's preference becomes everyone's rule | Rules start in their project. Scope widens only when **2–3 separate projects** back them, and client-specific rules never leave their project. |
| A bad rule keeps hurting | Bandits show it less and less. Attribution retires it once it is 90% sure the rule costs more than 5 points per draft. People can turn it off in one click. |
| A good rule retired by bad luck | Retirement depends on how much evidence there is, not on a fixed gap, and compares against drafts where the rule was held back at random once there are enough. |
| Content requests mistaken for lessons | The rule writer is told to skip one-offs and requests. Reworded duplicates merge instead of piling up. |
| Analysis results drift between clients | Analysis settings are never explored. |
| Client confidentiality | Rules are short generic sentences. Prompt keeping is off by default, covers brief-level agents only, masks personal details, and respects each project's opt-out. Nothing is uploaded. |
| "Better" by our own measure, worse in reality | Silence is never counted as approval. The replay benchmark uses a held-out set with no leakage. Fine-tuning examples must pass an automatic check. |
| Being unable to undo a change | Every rule has a status (active, disabled, retired) and a recorded reason. `LEARNING_BANDITS=false` turns exploration off. Provenance shows exactly what produced every draft. |

---

## 11. How the system improves over time

What to expect as people use it. The amounts of use are rough guides, not promises.

| Stage | Roughly when | What changes |
|---|---|---|
| **Day 1** | From the first corrected draft | Costs are measured. The rule writer turns corrections into project rules, and the next task in that project already uses them. |
| **First few weeks** | 2–3 projects with similar corrections | Rules start applying to the same study type, then house-wide. Duplicates merge into a smaller set of well-supported rules. |
| **After ~5–10 drafts per agent with and without a rule** | | Attribution becomes meaningful, and the held-back drafts take over as the fair comparison. Helpful rules move up the ranking. Harmful ones are shown less straight away, and retired once the evidence is clear. |
| **After ~30 drafts per rule** | | Bandits settle. Proven rules are shown almost every time (about 87% in the example above), and unproven ones are rarely shown. |
| **When model candidates are listed** | Tens of drafts per model | The model people correct least for each role is chosen most of the time. |
| **~50 kept examples per agent** | Needs prompt keeping on | A first fine-tune is worth trying. The fine-tuned model can then be added as a model candidate, and the bandit decides from real corrections whether it is better. |
| **Later** | | Checking the graders against people's judgement, and graders for codeframes and sample plans. Reinforcement fine-tuning (RFT) against those graders. Replay benchmarks for more stages. |

The important property is that **every step is checked by the same measure**: correction
cost. A fine-tuned model is not assumed to be better. It joins as one more candidate,
and has to earn its traffic the same way a rule does.

---

## 12. Current state (30 November 2026)

- 324 agent drafts recorded, 70 with a human reaction. Questionnaire drafts have a mean
  cost of about 16%.
- 104 survey programming lessons, and 1 learned agent rule (coding: merge duplicate codes
  with equivalent meanings).
- Bandits for rules are on. No model candidates are listed.
- Prompt keeping was turned on today, so fine-tuning examples start from now.
- No replay cases yet: there are no past programming plans in the database.

---

## 13. Settings

| Setting (`backend/.env`) | Default | Effect |
|---|---|---|
| `LEARNING_BANDITS` | `true` | Thompson sampling over rules (and models if listed). `false` shows every relevant rule. |
| `MODEL_CANDIDATES` | empty | `role=model_a\|model_b;role2=…` lets the bandit choose between models for a role |
| `LEARNING_STORE_PROMPTS` | `false` | Keep masked prompts and outputs of brief-level agents for fine-tuning data |

Projects can opt out of learning individually. Nothing is recorded for them, ratings included.

---

## 14. Where it lives

| What | Where |
|---|---|
| Correction cost and episodes | `backend/app/learning/reward.py` |
| Provenance | `backend/app/learning/provenance.py` |
| Learned rules, attribution, retirement | `backend/app/learning/rules.py` |
| Programming lessons | `backend/app/learning/lessons.py` |
| Bandits | `backend/app/learning/bandits.py` |
| Replay benchmark | `backend/app/learning/replay.py` |
| Fine-tuning datasets | `backend/app/learning/datasets.py` |
| API | `backend/app/api/routes_learning.py` (`/api/learning/…`) |
| Screens | `frontend/src/Lessons.tsx`, `frontend/src/AgentRules.tsx` |

Main endpoints:

- `GET /api/learning/correction-cost`
- `GET /api/learning/rules`
- `GET /api/learning/bandits`
- `GET /api/learning/datasets`
- `GET /api/learning/datasets/{stage}?kind=sft|dpo`
- `POST /api/learning/replay-runs`
- `GET /api/learning/replay-runs/compare`
