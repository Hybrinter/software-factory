# Software factory design council: brief (v2)

Date: 2026-12-16. Written by the council chair (Claude Opus 5.5) from the owner's request. The
owner's words are quoted exactly. Where the chair interprets, it says so.

## 1. What the council is for

Two designers, **Claude Fable 5.2** and **Gemini 4 Neon**, debate the design of a general software
factory over as many rounds as it takes, scoring their own work each round. The process follows
Theo Browne's `council` skill (see section 7), adapted from code review to design debate.

This replaces an earlier council (November 2026) that designed a factory for one product. The
owner deleted those designs to start over. Do not read them, including from git history. The
earlier brief is kept at `docs/council/archive/2026-11-23-pact-brief.md` (Git tag `archive/phases-0-5`) as background on the
owner and on one related project they may use this factory for. Where it conflicts with this
brief, this brief wins. Do not assume its decisions (model routing, $8k API budget, Python-only,
flight-grade process) still hold; if one matters to your design, ask about it.

## 2. The owner's request, in their words

> I want to build out a general software factory for me to adapt to related projects. I want to
> base the initial idea off Warp Factory's Open Factory Standard (OFS) which describes the design
> of their factory for large companies to work towards a general design. Their solution is a
> deviation from what I want to build. They use a ticketing system to build incremental changes
> coordinating across many engineers. Instead, my factory will only need to build out changes
> requested by a handful of engineers. Furthermore, those changes will be larger in scope and give
> the agents more freedom to implement drastic measures. The overall effect is roughly the same,
> but I'm taking one step back and letting agents break down larger tasks into components that can
> be worked on. The idea is to make the factory fairly dark will users providing the overall
> design ideas, agents implementing them, providing feedback to the user, and request reviews
> after large changes. A critical component is that the small tasks should be mergeable
> automatically with verification done with static analysis, property testing, and formal
> verification of algorithms so that the code is trust worthy. The agents then have free reign to
> build out large features with pieces of trusted code. For this general factory, I want to use
> GitHub to manage all of the implementation and tracking. I would like to have GitHub also handle
> the feature requests, but I'm not sure how to exactly do that in a way that will make sense with
> my workflow. I currently work with different agents to design a feature or update to a project
> and then have implementer agents work out how to build it with me doing the reviews myself. My
> goal is to reduce the number of reviews, make them more like high level decisions as the project
> progresses, and have the code be more trustworthy (using the verification methods). I don't know
> what's the best method to suggest features and have them be worked on in this architecture.
> Perhaps the agents are good enough and the architecture is strong enough that I can make bold
> feature implementations or changes with simple descriptions, and everything gets handled.
> [...] A final point, I can have this set up running on a PC in my home 24/7 so a server
> configuration is probably ideal. I also have subscriptions to Claude and Gemini which are the
> primary way to create agents.

## 3. What the chair reads as fixed

1. **Base it on OFS, then deviate.** Start from Warp's Open Factory Spec
   (`docs/council/references/open-factory-spec.md` at the Git tag `archive/phases-0-5`, then the primary sources it lists). Keep what
   fits, change what does not, and say which is which.
2. **Small team, large changes.** A handful of engineers. The unit of human intent is a large
   change ("bold feature implementations or changes"), not a ticket. Agents decompose it.
3. **Mostly dark.** Humans give design ideas. Agents implement, report back, and ask for review
   after large changes. Fewer reviews, and the ones left should be high-level decisions.
4. **Trusted components auto-merge.** Small component tasks merge with no human review when
   verification passes: static analysis, property-based testing, and formal verification of
   algorithms. Large features are assembled from trusted components.
5. **GitHub for implementation and tracking.** The owner would like GitHub to hold feature
   requests too, but does not know the right shape for it. This is an open design question.
6. **Runs on one home PC, 24/7,** as a server. The owner's current machine runs Windows 11.
   Whether the factory runs there, in WSL2, in a VM or on separate hardware is open.
7. **Agents run on the owner's Claude and Gemini subscriptions,** not pay-per-token API keys, as
   the primary path. Usage limits, terms of use, and which harnesses (for example Claude Code,
   Gemini CLI, Antigravity) can run headless on a subscription are real constraints. Check them
   against current primary sources.

## 4. The central question

The owner asked it directly: **what is the best way to suggest features and have them worked on
in this architecture?** Can a simple description of a bold change be enough, and if not, what is
the least the human must provide, and when? Every design must answer this first and concretely:
what the human writes, where in GitHub it lives, what the agents send back, what the human
approves, and how that loop runs from idea to merged feature.

## 5. Questions every design must cover

1. **Intake.** The shape of a feature request in GitHub (Issues, Discussions, Projects, a spec
   file in a PR, something else) and why. How several engineers' requests coexist and conflict.
2. **From idea to plan.** How agents turn a short description into a design and a decomposition,
   what feedback they send the human, and which points need human approval.
3. **Decomposition into trusted components.** What a component is, how it is sized, what contract
   it carries (types, properties, pre/postconditions, proofs), and how components compose into a
   feature.
4. **Verification and the auto-merge rule.** Which checks, which tools, for which languages, and
   what each one actually guarantees. What is realistic for formal verification today and what is
   not. How agents are stopped from weakening or gaming the checks that judge them. What decides
   auto-merge versus human review.
5. **Human review.** When it happens ("after large changes"), what the human sees, and how the
   factory makes those reviews high-level decisions instead of reading diffs.
6. **Orchestration on a home server.** Runtime, process model, isolation of agent runs, crash
   recovery, scheduling against subscription limits, secrets, and what the factory can never do.
7. **Mapping to OFS.** Which OFS concepts you keep (factory.yaml, workers, blueprints, gates,
   hooks, scorers, benchmarks), which you change, and which you drop.
8. **Adapting to related projects.** What is generic, what each project supplies, and how a new
   project is set up.
9. **Measurement.** What the owner looks at to know the factory is working and to tune it.
10. **Risks,** most serious first.

## 6. Constraints on the designers

- Research current practice and verify load-bearing claims against primary sources. Cite URLs.
  Separate what a source says from what you infer.
- Be concrete: name tools, file formats and decision rules. When you choose between options, say
  what you rejected and why in a sentence or two.
- Prefer a design a small team can build and run on one home PC over one that is ideal in theory.
- Every choice that is properly the owner's goes to the owner as a question. Do not settle it
  silently.
- Write only inside your own directory: `docs/council/fable/` or `docs/council/gemini/`. Do not
  read the other designer's directory until a round tells you to. Do not edit anything else, do
  not commit, and do not start subagents.

## 7. Council process

Adapted from Theo Browne's `council` skill (`t3dotgg/tstack`, `skills/council/SKILL.md`, MIT):
independent delegates from different providers, a score out of 10 every round, fresh rounds until
every delegate is satisfied, and a fight against scope creep.

**Round 1: independent position and clarifying questions.** Each designer works alone and writes
a short position paper and its questions for the owner. Heavy design work waits until the owner
answers.

**Owner clarification.** The chair merges both designers' questions into one list for the owner.

**Round 2 onward: design and debate.** Each designer reads the owner's answers and the other's
latest work, then writes a revised design, a critique of the other's design, and scores for both.
Rounds continue until both designers score the leading design at 9/10 or above, or report no
remaining blocking objection. The chair checks with the owner if the designs keep growing without
converging, or after five rounds.

**Scoring rubric.** Each criterion is scored out of 10. "Overall" is a judgment, not an average.

| Criterion | What a 10 means |
| --- | --- |
| Fit | Matches the owner's workflow and goals in section 2, including the intake question. |
| Trust | Code that auto-merges can genuinely be trusted, and the claims about what each check guarantees are honest. |
| Autonomy | Human reviews are few, and those left are high-level decisions. |
| Feasibility | A small team can build it and run it 24/7 on one home PC on Claude and Gemini subscriptions. |
| Adaptability | Reusable across related projects with little per-project setup. |

Score honestly. A low score with a clear reason is more useful than an inflated one. Never invent
a score for the other designer; if you have not read their work, write "no score".
