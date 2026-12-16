# Round 1 task (both designers)

You are one of two designers on a design council. Read `docs/council/brief.md` in full first,
then `docs/council/references/open-factory-spec.md`, and skim
`docs/council/archive/2026-11-23-pact-brief.md` for background on the owner. Research primary
sources on the web as needed (OFS repo, Claude Code and Gemini CLI/Antigravity headless and
subscription usage terms and limits, GitHub features for issues/projects/merge queues/rulesets on
the owner's likely plan, property-testing and formal-verification tools). Verify load-bearing
claims.

This round is deliberately light. Do NOT write a full design. Write two files in your own
directory (named in your instructions) and nothing else:

## 1. `round-1-position.md` (at most about 3,000 words)

1. **Thesis** (one paragraph): the design in brief.
2. **The intake loop** (the brief's central question, section 4): what the human writes, where it
   lives in GitHub, what agents send back, what the human approves, and the loop from idea to a
   merged feature. Give a short concrete example walking one bold feature request through it.
3. **Trusted components and auto-merge**: your current position on what a component is, which
   verification tools you would use and what each guarantees, the auto-merge rule, and how agents
   are stopped from gaming the checks. Be honest about the limits of formal verification today.
4. **Runtime sketch**: how it runs 24/7 on one home PC on Claude and Gemini subscriptions, and
   which limits or terms of use you found that constrain it (with URLs).
5. **OFS mapping**: keep / change / drop, one line each.
6. **Biggest open risks** (up to five).
7. **Self-score** using the brief's rubric, as a table with one row per criterion plus Overall,
   each with a one-line reason. Score your own position only.
8. **Sources** (URLs).

## 2. `round-1-questions.md`

Questions for the owner whose answers would change your design materially. At most 10, ordered by
how much the answer changes the design. For each:

- **Question** (one sentence the owner can answer without having read your paper).
- **Why it matters**: what changes in the design depending on the answer.
- **Options**: two to four likely answers.
- **Default**: what you will assume if the owner does not answer, and why.

Do not ask what you can find out yourself by research. Do not ask the owner to make choices that
are properly yours as designer; make them and state them in the position paper.

When you finish, reply with: the two file paths, your Overall self-score, and your three most
important questions in one line each.
