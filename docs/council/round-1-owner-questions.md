# Round 1: questions for the owner

Compiled by the chair on 2026-12-16 from `fable/round-1-questions.md` (10 questions) and
`gemini/round-1-questions.md` (8 questions). Overlapping questions are merged. They are ordered
by how much the answer changes the design. Each question names its source and the default the
designers will assume if it goes unanswered. Reply with option letters, free text, or both.

## Where the council stands after round 1

| Delegate | Fit | Trust | Autonomy | Feasibility | Adaptability | Overall |
| --- | --- | --- | --- | --- | --- | --- |
| Claude Fable 5.2 | 7 | 6 | 7 | 6 | 6 | 6/10 |
| Gemini 4 Neon | 8 | 8 | 8 | 6 | 8 | 7/10 |

Both designers reached the same overall shape on their own:

1. **Request.** You file a short GitHub issue from an issue form ("what, why, constraints").
2. **Gate 1.** Agents send back up to five questions with defaults, and a pull request containing
   a design brief of at most two pages plus *contracts*. Contracts are the interfaces, the
   properties each component must satisfy, and how strongly each one will be verified. You
   approve that pull request. This is the one place where intent gets pinned down.
3. **Dark build.** Each component is a sub-issue of the request. Its pull request auto-merges
   into a `feature/<slug>` branch when a deterministic gate passes: static analysis, property
   tests, mutation testing, and for algorithm kernels a proof or bounded model check. Agents
   cannot edit the gate or the approved contracts.
4. **Gate 2.** The finished feature comes to you as one `feature/<slug>` to `main` pull request.
   It carries an evidence report, not a diff to read.
5. **Your touches per feature.** Two or three: approve the brief, accept the feature, and answer a
   `decision-needed` comment if a proof or contract runs into trouble.
6. **Runtime.** A small Python daemon in WSL2 polls GitHub and runs the official `claude -p` and
   Antigravity `agy -p` CLIs on your subscriptions. It uses SQLite for state and throwaway
   containers for builds and checks.

Main differences still open (for round 2, not for you):

- **Who writes what.** Fable has one vendor write contracts and tests and the other write code.
  Gemini has a different-vendor auditor whose PASS is required to merge. Fable lets the auditor
  veto but never approve.
- **Whether questions block.** Fable opens the brief straight away on default answers and does not
  wait for replies. Gemini asks first.
- **What CrossHair is worth for Python.** Fable treats it as testing, not proof. Gemini counts it
  as bounded formal verification.
- **Facts the two disagree on.** Fable says Gemini CLI stopped serving AI Pro and Ultra
  subscribers on 2026-06-18, which leaves Antigravity CLI. Gemini quotes Gemini CLI daily limits
  for those plans. Both will re-check in round 2.

---

## Q1. Languages

**Question.** Which programming languages will the projects built by this factory use?

**Why it matters.** Proof tools depend on the language. Rust has real ones (Kani, Verus). Python
has strong property testing (Hypothesis) and bounded symbolic checking (CrossHair). It has no
mature proof tool, and CrossHair stops working on NumPy and PyTorch code. For a Python project,
"formally verified" therefore means the algorithm is written in Rust or Dafny and called from
Python. *(Fable Q1, Gemini Q2)*

- a. Python only
- b. Python, with Rust for the algorithms that need proofs or speed
- c. Rust first, with thin Python or TypeScript wrappers
- d. Also TypeScript, Go, C or C++

**Default:** b.

## Q2. Kinds of project

**Question.** What kinds of software are the "related projects"?

**Why it matters.** Contracts, property tests and proofs work well on logic with clear inputs and
outputs. They work poorly on user interfaces, trained models and exploratory work. The answer
sets how much of a typical feature can be trusted automatically. It also decides whether the
factory needs a separate path for the rest, such as visual evidence or model-evaluation
thresholds. *(Fable Q4)*

- a. Like PACT: algorithms, control logic, data handling, services, some ML
- b. The above plus substantial ML training and evaluation
- c. The above plus user interfaces or web applications
- d. Varied; can't say yet

**Default:** a, with no user-interface path in the first version.

## Q3. Approve the plan before coding?

**Question.** After you file a bold request, do you want to approve a short agent-written brief
and its contracts before agents write code, or should agents go ahead and only ask you once the
whole feature is built?

**Why it matters.** Verification only proves code matches a contract, not what you had in mind.
Approving first stops the factory spending days of quota building the wrong thing with high
confidence. Skipping it is closer to "simple description, everything gets handled", but more
runs are wasted and auto-merged pieces are trusted less. *(Gemini Q3; Fable assumes approval)*

- a. Always approve the brief first (two gates per feature)
- b. Approve first only for bold or ambiguous requests; small clear ones go straight through
- c. Never; only show me the finished feature

**Default:** a, with an opt-out you can write into a request.

## Q4. Where finished work lands

**Question.** Components auto-merge onto a `feature/<slug>` branch. When the assembled feature
passes every check, should it wait for your approval before reaching `main`, or land first and be
reviewed by you afterwards?

**Why it matters.** "Request reviews after large changes" can mean either. Approve-first keeps
`main` at a state you have accepted, but features queue up while you are away. Land-first keeps
the factory moving, but rejecting a feature means reverting it, possibly with later work built
on top. A third option has standalone library components land on `main` straight away so other
features can reuse them. *(Fable Q2, Gemini Q7)*

- a. Always wait for my approval
- b. Always land first; I review afterwards and can revert
- c. Wait at first, then switch a project to land-first once its spot checks stay clean
- d. Also let reusable library components auto-merge straight to `main`

**Default:** c.

## Q5. Who uses it, and on whose subscriptions

**Question.** Who are the "handful of engineers", and would their requests run on your personal
Claude and Google subscriptions or on their own?

**Why it matters.** This is the biggest feasibility risk both designers found. Anthropic's Claude
Code terms say plan limits "assume ordinary, individual usage". They also bar routing requests
through plan credentials on behalf of other users. Google's terms are similar. Your own work on
your own plan fits that wording. Other engineers' requests running on your plan likely does not,
and would share one quota anyway. *(Fable Q3, Gemini Q1)*

- a. Only me for now; others may join later
- b. Two to five people, all on my subscriptions
- c. Two to five people, each with their own subscription
- d. We would move to Team plans or API keys for shared use

**Default:** a. The design keeps a per-person credential boundary so others can join on their
own credentials later.

## Q6. Subscription tiers, the factory's share, and privacy

**Question.** Which Claude plan (Pro, Max 5x, Max 20x, Ultra) and Google plan (AI Pro, AI Ultra)
do you have? How much of each weekly allowance may the factory use? Can these projects' code be
processed under consumer-plan privacy terms?

**Why it matters.** Both vendors use a five-hour window inside a weekly limit and publish no exact
numbers. The tier and the factory's share decide how many agents run at once and how many
components merge per week. Consumer plans also lack the no-training terms of API or enterprise
plans, which may matter for flight or proprietary code. *(Fable Q5, Gemini Q4)*

- a. Claude Max 20x or Ultra and Google AI Ultra; the factory may use most of it
- b. Claude Max and Google AI Pro; the factory may use about two thirds
- c. Claude Pro and Google AI Pro; the factory uses what's left over
- d. Privacy: consumer terms are fine / some projects need API or enterprise terms

**Default:** b, with the factory capped at 70% of each weekly window and consumer terms
acceptable.

## Q7. Paid fallback

**Question.** When a subscription window runs out, or a vendor changes its terms, may the factory
spend money on pay-per-token API keys or overage credits, and up to how much a month?

**Why it matters.** Subscription rules changed twice in the last six months. Anthropic announced
and then paused moving headless use to separate credits, and Google moved subscribers from Gemini
CLI to Antigravity CLI. With no fallback the factory stops when quota runs out. With one it keeps
going at a capped cost. The earlier brief's $8k API budget is not assumed to still exist.
*(Fable Q10)*

- a. No; the factory waits for the next window
- b. Yes, up to a small monthly cap (for example $50 to $200)
- c. Yes, with a larger budget (say how much)

**Default:** a. The factory reports the hours it lost waiting.

## Q8. GitHub plan

**Question.** Will you pay for GitHub Pro on your personal account (about $4 a month), or move the
repositories into a GitHub organisation on the Team plan?

**Why it matters.** On the free plan a private repository has no rulesets, required checks or
auto-merge. The rule that "agents cannot merge or edit the checks that judge them" would then be
a convention, not something GitHub enforces. Merge queues aren't available for private
repositories on any plan below Enterprise, so the factory queues merges itself either way.
*(Fable Q6, Gemini Q5)*

- a. Stay on the free plan
- b. GitHub Pro on my personal account
- c. An organisation on the Team plan
- d. Make the repositories public (everything is free, and visible)

**Default:** b now; an organisation on Team when a second engineer joins.

## Q9. Where it runs

**Question.** Should the factory run on your current Windows 11 PC (inside WSL2) or on a separate
machine? Is the PC also your daily driver?

**Why it matters.** Unattended agents need Linux-style isolation: WSL2 or a VM on Windows.
Claude Code's sandbox doesn't support native Windows. A shared desktop brings Windows Update
reboots, CPU and memory contention (the Z3 and Kani solvers spike memory), and agents running
beside your personal files. A dedicated box removes those at the cost of hardware.
*(Fable Q9, Gemini Q6)*

- a. WSL2 on my current PC, which I also use day to day
- b. WSL2 or a Hyper-V VM on my current PC, dedicated to the factory
- c. A separate Linux machine or mini PC

**Default:** a, with CPU and memory caps and heavy verification scheduled at night.

## Q10. How you want to design features

**Question.** When a request needs design work, do you want to answer written questions and
approve a brief in GitHub on your own time, or keep designing in live sessions with an agent as
you do now?

**Why it matters.** Written intake lets the factory start while you're away and suits several
engineers. Live sessions get more of your intent across, but need a local `/design` skill that
ends the session by filing the same brief pull request. *(Fable Q7)*

- a. Written, in GitHub, on my own time
- b. Live sessions that end by filing the brief
- c. Both, depending on the size of the change

**Default:** c.

## Q11. Evidence for outside reviewers

**Question.** Must the general factory produce evidence for outside reviewers, such as tracing
each requirement to its proof or test for NASA? Or does that belong only to a PACT-specific
version?

**Why it matters.** Traceability adds requirement IDs, pinned tool versions and an evidence
archive to every project. It's cheap to leave room for and expensive to impose everywhere.
*(Fable Q8, Gemini Q8)*

- a. Yes, in the general factory for every project
- b. An opt-in "audit" profile per project (used for PACT)
- c. Not needed

**Default:** b. Every acceptance property gets a stable ID either way, so it can be added later.
