# Round 2 task (both designers)

Read, in this order:

1. `docs/council/owner-answers-round-1.md` (the owner's answers and the chair's reading; these
   override anything earlier where they conflict)
2. `docs/council/round-1-owner-questions.md` (the compiled questions, including the chair's note
   on where the two round 1 positions differ)
3. The other designer's round 1 files (`round-1-position.md` and `round-1-questions.md` in their
   directory). You may now read them.
4. Your own round 1 files, and `docs/council/brief.md` again as needed.

The biggest change: **the factory does not own verification.** Each target repository configures
its own checks, and the factory must respect them. Redesign around that. Keep the factory
repository-agnostic and language-agnostic, with the factory itself written primarily in Python.

## Write three files in your own directory

### 1. `round-2-design.md` (at most about 6,000 words)

A complete but compact design. Cover every question in the brief's section 5, in that order,
starting with the intake loop. In addition, it must answer:

- **The repository contract.** What a target repository must declare for the factory to work on
  it (for example a file such as `.factory/repo.yaml`): which checks exist and are required, which
  paths are protected, how to run checks locally, what counts as a component, risk hints. Show a
  short example. Say what the factory does when a repository's checks are missing or weak.
- **Respecting checks.** How the factory guarantees agents cannot weaken, skip, or game the
  repository's checks, and how that is enforced (by GitHub, by the gate, or by convention, and
  which).
- **Per-feature contracts.** Whether agents still write new properties or tests for each feature
  as part of the plan the owner approves, who writes them, and how they become part of the
  repository's checks.
- **Scientific and engineering work.** How the loop handles numerical code and analysis work
  (tolerances, reference results, convergence, data, notebooks or reports) where "correct" is
  not a simple pass or fail.
- **Throughput on Claude Max 5x and Google AI Pro.** A rough, honest estimate of what the factory
  can get through in a week on these plans, which model does which job, and what it does when a
  window runs out. Cite current primary sources for limits and terms.
- **The fact in dispute.** Whether Gemini CLI still serves Google AI Pro subscribers or whether
  Antigravity CLI is now the only subscription path. Check the primary source and state the
  answer with a URL.
- **Build plan.** A phased plan to build the factory itself, each phase with an exit test.

Keep it shorter than it could be. Fight scope creep: every mechanism must earn its place against
the owner's goals (fewer reviews, high-level decisions, trustworthy auto-merge, one home PC).

### 2. `round-2-critique.md` (at most about 1,500 words)

A critique of the other designer's round 1 position, in light of the owner's answers: what they
got right that you are adopting (say so explicitly), what is wrong or now obsolete, and any
factual claim of theirs you checked and found false (with the source).

### 3. `round-2-scores.md`

Two tables using the brief's rubric (Fit, Trust, Autonomy, Feasibility, Adaptability, Overall),
each criterion with a score out of 10 and a one-line reason:

- your own `round-2-design.md`;
- the other designer's **round 1 position** (their round 2 design is being written at the same
  time; do not read it).

Then list your **blocking objections**, if any: things that must change in either design before
you would score it 9/10 or higher.

## Rules

Write only in your own directory. Do not edit any other file, do not commit, and do not start
subagents. Do not read the other designer's round 2 files even if they appear while you work.
Research freely on the web and cite primary sources.

When you finish, reply with the three file paths, both Overall scores, and your blocking
objections in one line each.
