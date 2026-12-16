# Round 1 questions for the owner: Claude Fable 5.2

Ordered by how much the answer changes the design. Each can be answered without reading the
position paper.

## 1. Languages

**Question.** Which programming languages will the projects built by this factory use?

**Why it matters.** Verification tools are tied to a language. Rust has real proof tools (Kani,
Verus). Python has strong property testing but no mature proof tool, so "formally verified" for
Python means writing the algorithm in another language (Dafny or Rust) and calling it. The answer
decides what "formal verification of algorithms" can honestly mean, and which tool sets the
factory must support first.

**Options.**
- Python only.
- Python, with Rust for the algorithms that need proofs or speed.
- Rust first.
- Something else as well (TypeScript, C or C++).

**Default.** Python with Rust for algorithmic kernels. The earlier PACT brief said Python first
with Rust for demanding functions, and this pairing gives real proofs where they matter.

## 2. Review before or after landing

**Question.** When agents finish a large feature and every check passes, should it wait for your
approval before it reaches `main`, or land on `main` and then be reviewed by you afterwards?

**Why it matters.** You wrote "request reviews after large changes", which can mean either.
Approval first keeps `main` in a state you have accepted, but features queue up when you are
away. Landing first keeps the factory moving, but a rejected feature must be reverted, possibly
with later work built on it. The answer sets the branching model and how many times you are
interrupted per feature.

**Options.**
- Always wait for my approval.
- Always land first; I review after and can revert.
- Wait for approval at first, and switch a project to land-first once its record is good.
- I choose per request.

**Default.** Wait for approval at first, with a per-project switch to land-first once spot checks
of auto-merged work stay clean. Trust should be earned from measurements.

## 3. Who uses it, and on whose subscriptions

**Question.** Who are the "handful of engineers", and would their requests run on your personal
Claude and Google subscriptions or on their own?

**Why it matters.** Anthropic's published terms say plan limits "assume ordinary, individual
usage" and forbid routing requests through plan credentials on behalf of other users. One person
running their own work is within that wording. Several people sharing one person's plan is not
clearly covered, and would also share one quota. The answer decides between one account, a
subscription per engineer, or a Team plan, and who may approve what.

**Options.**
- Only me for now; others may come later.
- Two to five people, all on my subscriptions.
- Two to five people, each with their own subscription.
- We would move to Team plans.

**Default.** Only you for now. The design allows more engineers, but each one's work runs on
their own credentials.

## 4. Kinds of project

**Question.** What kinds of software are the "related projects": mostly libraries, algorithms,
services and data or ML pipelines like PACT, or also user interfaces and web applications?

**Why it matters.** Contracts, property tests and proofs work well on logic with clear inputs and
outputs. They work poorly on user interfaces, trained models and exploratory work. The answer
decides how much of a typical feature can be trusted automatically, and whether the factory
needs a separate path (visual evidence, model evaluation gates) for the rest.

**Options.**
- Like PACT: algorithms, control, data handling, services, some ML.
- The above plus substantial ML training and evaluation.
- The above plus user interfaces or web applications.
- Varied; cannot say yet.

**Default.** Like PACT, with some ML. ML training gets evaluation thresholds in place of
property tests; there is no user-interface path in the first version.

## 5. Subscription tiers and the factory's share

**Question.** Which Claude plan (Pro, Max 5x, Max 20x, Ultra) and Google plan (AI Pro, AI Ultra)
do you have, and how much of each weekly allowance may the factory use before it must leave the
rest for your own interactive work?

**Why it matters.** Neither vendor publishes exact numbers, and both use a five-hour window
inside a weekly limit. The tier and the factory's share set how many agents run at once, how
many components merge per week, and which model does which job. On a small tier the factory
would have to give the frontier models only planning and proof work.

**Options.**
- Claude Max 20x or Ultra and Google AI Ultra; the factory may use most of it.
- Claude Max and Google AI Pro; the factory may use about two thirds.
- Claude Pro and Google AI Pro; the factory uses what is left over.

**Default.** Claude Max and Google AI Pro, with the factory capped at 70% of each weekly window
and paid overage switched off.

## 6. GitHub plan

**Question.** Will you pay for GitHub Pro on your personal account (about $4 a month), or move
the repositories into a GitHub organisation on the Team plan?

**Why it matters.** `Hybrinter` is a personal account and the factory repository is private. On
the free plan a private repository has no rulesets, no required checks and no auto-merge, so the
rule "agents cannot merge or edit the checks that judge them" would be a convention and not
enforced by GitHub. An organisation adds finer roles for several engineers. Merge queues are not
available for private repositories on either plan, which I have designed around.

**Options.**
- Stay on the free plan.
- GitHub Pro on the personal account.
- An organisation on the Team plan.
- Make the repositories public (everything becomes free, and visible).

**Default.** GitHub Pro now, and an organisation on Team when a second engineer joins.

## 7. How you want to design

**Question.** When a request needs design decisions, do you want to answer written questions and
approve a short brief in GitHub in your own time, or keep designing in a live session with an
agent as you do now?

**Why it matters.** Written intake lets the factory start work while you are away and suits
several engineers. A live session gets more of your intent into the design. Supporting live
sessions means building a design skill for your local agent that files the result in the same
form.

**Options.**
- Written, in GitHub, in my own time.
- Live sessions, which end by filing the brief.
- Both, depending on the size of the change.

**Default.** Both. Written is the standard path; a live session produces the same brief and
contracts.

## 8. Flight-grade evidence

**Question.** Must the general factory produce evidence for outside reviewers, such as tracing
each requirement to its proof or test for NASA, or does that belong only to a PACT-specific
adaptation?

**Why it matters.** Traceability adds requirement identifiers, an evidence archive, and higher
minimum verification levels to every project. It is cheap to leave room for and expensive to
impose everywhere.

**Options.**
- Yes, in the general factory.
- Only in the PACT adaptation.
- Not needed.

**Default.** Only in the PACT adaptation. The general factory gives every acceptance property a
stable identifier, so traceability can be added without rework.

## 9. Where it runs

**Question.** Should the factory run on your current Windows 11 PC inside WSL2, or on a separate
machine, and can that machine stay on without sleeping or being used for other heavy work?

**Why it matters.** Unattended agents need Linux-style isolation, which on Windows means WSL2 or
a virtual machine. A shared desktop brings reboots for updates, competition for memory and CPU
with your own work, and agents running beside your personal files. A dedicated machine removes
those at the cost of hardware.

**Options.**
- WSL2 on the current PC, which I also use day to day.
- WSL2 on the current PC, dedicated to the factory.
- A separate Linux machine or mini PC.

**Default.** WSL2 on the current PC, also used day to day, with heavy verification scheduled at
night.

## 10. Paid fallback

**Question.** When a subscription window is used up, or a vendor changes its terms, may the
factory spend money on pay-per-token API keys or overage credits, and up to how much a month?

**Why it matters.** Subscription rules changed twice in the last six months. With no fallback the
factory stops when quota runs out or a rule changes. With one it keeps going at a cost that must
be capped. The earlier brief mentioned about $8k of API spend; I have not assumed it still
exists.

**Options.**
- No. The factory waits.
- Yes, with a small monthly cap (for example $50 to $200).
- Yes, with a large budget.

**Default.** No. The factory waits for the next window and reports the hours it lost.
