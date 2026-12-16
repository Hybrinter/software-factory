# Software factory design council: brief

Date: 2026-11-23. Written by the council chair from the owner's own answers. Where the owner's
words are quoted, they are quoted exactly. Where the chair is interpreting, it says so.

## 1. What you are asked to do

Design a **software factory**: a system in which AI coding agents design, build and iterate a
software product toward a final deliverable, with a human owner who defines the product, approves
what it must do, and reviews only the changes whose risk warrants it.

You are one of two independent designers (one Claude Fable 5.2, one Gemini 4 Neon). Each produces a
complete design alone. Afterwards each will critique the other's design, and the owner will pick
or blend. Do not look for or read the other designer's work during this phase.

This is a design task. Write no factory code. Your output is one design document (section 8).

## 2. The owner and the first product

The owner is one person with limited time. In their words: "Given the lack of time I will have to
manually review all of the merges required to build such a project and the desire to try frontier
coding techniques with agents, the software factory seemed an appropriate step to try."

The first product is **PACT** (Plume Autonomous Capture Technology). The owner: "This is not
really a capstone, but rather a NASA-approved flight experiment to the ISS. That means we're
looking for strong rigor to show that the system will behave as expected."

PACT is an ISS-attached external payload. It detects, segments and tracks industrial plumes in
multispectral imagery with a neural detector, drives a single-axis elevation gimbal to keep plumes
boresighted, stores science products with integrity checks, and exchanges authenticated commands
and downlink with the station over a CCSDS link, with no real-time ground control. It includes
fault detection and a latched SAFE mode.

An existing PACT repository is at `/home/owner/Plume-Autonomous-Classification-and-Tracking`
(552 commits, Python `uv` workspace). You may read it, read-only, for **product context only**:
what kind of system the factory must be able to build. It will not be continued. Useful entry
points: `README.md`, `09-final-spec.md` (vision models only), `docs/requirements/vcrm.toml`,
`docs/design/`, `docs/validation/`, `docs/adr/`.

## 3. Decisions the owner has already made

Treat these as fixed. If you think one is a mistake, design to it anyway and say so in your
"Disagreements with the brief" section.

1. **Clean rebuild.** PACT is rebuilt in a new repository against a new, complete spec.
   `09-final-spec.md` covers only the vision models and will become a subset of the new spec.
2. **The PACT spec is written after the factory is designed.** Owner: "Drafting the spec for PACT
   will be something after the software factory is designed. That will be a long process in order
   to ensure that the system the agents will design is sufficiently matching my intended goals."
   Do not draft PACT's spec. Do design the process by which it gets drafted.
3. **Agents draft, the owner approves.** Agents may propose architecture, requirements and design
   changes. Nothing in the approved spec changes without the owner's approval.
4. **Blank slate.** An earlier factory design exists at `/home/owner/software-factory`. The owner
   was not consulted on its decisions and does not trust it. Do not read that directory. Design
   from first principles and current practice.
5. **Flight-grade rigor.** Strong verification is the point, even if the factory takes longer to
   stand up.
6. **Risk-based review.** Owner: "Modern in my case feels close to a dark factory but with the
   addition of risk-based evaluation determining whether software gets auto-merged or sent to me
   for review." Agents merge routine changes without the owner reading code. Changes to core
   algorithms, the spec, and the checks themselves go to the owner.
7. **Generic from the start.** The factory is a general tool; PACT is its first product. The
   factory repository (`Hybrinter/software-factory`) "will eventually be copied to a new repo for
   PACT software factory."
8. **The owner tunes three things while the factory runs:** the product definition, the factory
   itself (prompts, routing, checks, workflow), and cost and speed. The owner did **not** ask for
   the factory to improve itself autonomously. The factory should give the owner the measurements
   needed to tune it.
9. **Python first.** Owner: "the codebase should be python-only for the initial design with the
   opportunity to switch to rust for the most demanding functions to speed up overall operation."
10. **Model routing.** Owner's words:
    - "the best choice of agent will be opus 5.5 on medium for the vast majority of tasks."
    - "For verification/evaluation of model performance, I want that done by fable 5.2 on medium
      for the majority of tasks."
    - "When harder tasks cause opus 5.5 to fail, increase the effort level to high and then xhigh.
      If it fails beyond that, then switch to fable 5.2 on high. If that fails, I want an agent to
      break down the task further."
    - "If fable 5.2 is used for implementation, then gemini 4 neon should be used for evaluation."

    Chair's reading: the builder is Claude Opus 5.5 at medium effort; the independent evaluator of
    the builder's work is Claude Fable 5.2 at medium; the escalation ladder on builder failure is
    Opus medium -> Opus high -> Opus xhigh -> Fable high -> decompose the task; and when Fable
    builds, Gemini 4 Neon evaluates so the evaluator is never the same model as the builder.
    Design to this ladder. Define precisely what "fail" means at each rung and what triggers the
    next one.
11. **Runtime and budget.** Owner: "The agents will be able run via claude code and I have the
    equivalent of $8k of API spend." Gemini 4 Neon is reachable through Devin. Your design must
    include a cost model showing how a product of PACT's size fits in that budget, and what the
    factory does as the budget runs down.

## 4. Verification intent

Owner: "I will gain access to the hardware soon which means I'll be able to test how the code
performs with HIL testing. Before doing HIL testing, I would also like to verify with SIL testing.
These do not have to be hard setups and designed strictly to the common notion of HIL/SIL testing.
I'm interested in a more dynamic approach for things like SIL testing where formal verification
can reduce the amount of test points required as the code is already guaranteed to operate within
certain bounds."

So:

- Software-in-the-loop verification comes first; hardware-in-the-loop follows when hardware
  arrives. Neither has to follow the conventional rigid form.
- The owner wants formal verification and testing to work together: what is proved should shrink
  what has to be tested. Your design should say concretely how proved bounds reduce the test
  space, what tools make that practical for a Python codebase, and where it does not work.
- The output must let the owner show NASA reviewers that the system will behave as expected.
  Consider what evidence a flight-payload safety and software review expects, and how the factory
  produces it as a by-product of normal work.

## 5. Constraints and facts

- **Compute.** Owner: "The factory can also train and evaluate models, although hardware
  limitations (where the agents run) is important. This device for example does not have any CUDA
  support and therefore cannot be used for model training." The factory must treat where a job
  can run as a first-class concern: some work (model training, heavy simulation) cannot run on
  the machine the agents run on.
- **Hardware selection is done but deferred.** Owner: "I can provide the exact hardware now, but I
  feel like that's a side tangent after the generalized software factory is finished." Do not
  design around specific devices. Design so device specifics enter through the product spec.
- **Hosting.** GitHub, account `Hybrinter`. The factory repo is private.
- **Deadline.** Not given. State the assumption you make and how the design changes if the time
  available is much shorter.

## 6. Questions your design must answer

The owner asked directly: "I also want more meta questions answered like what does a spec look
like (.md, .txt, etc) and what's contained inside?" Answer that fully, then the rest.

1. **The spec.** What is a spec in this factory? File format(s), directory layout, the kinds of
   item it holds, what each item contains, how items reference each other, how it is versioned,
   and how a reader (human or agent) tells approved content from draft. Show a short worked
   example of each item kind.
2. **Spec drafting.** The process by which agents draft a complete product spec with the owner:
   how they elicit intent, how they present drafts for approval so the owner's time is used well,
   how ambiguity and conflict are surfaced, and how the owner knows the spec is complete enough
   to build from.
3. **Spec change while running.** How the owner changes the product definition mid-build and how
   that propagates to work in progress and to code already merged.
4. **Work decomposition.** How approved spec becomes tasks, who or what decomposes, how tasks are
   sized, ordered and made independent, and what the "break the task down further" step at the
   end of the escalation ladder does.
5. **Orchestration.** What drives the pipeline: code, an agent, or a mix. How runs are isolated,
   resumed after a crash, and run in parallel. How this works with agents invoked through Claude
   Code.
6. **Building.** What a builder agent receives, what it may touch, and what it must hand back.
7. **Evaluation.** The full set of checks between a builder's change and a merge, in order, with
   what each one catches. How the independent evaluator is kept independent. How you stop an
   agent from weakening or gaming the checks that judge it.
8. **Formal methods and simulation.** See section 4. Be specific about tools and about which
   classes of PACT-like logic each suits (mode logic, command authentication, control loops,
   estimators, image preprocessing, neural inference).
9. **Machine-learning work.** How model training and evaluation fit the factory: data and split
   custody, reproducibility, compute placement, and what "passing" means for a trained model.
10. **Risk-based merge.** How risk is determined for a change, what is auto-merged, what goes to
    the owner, what the owner sees when it does, and how the owner gains or loses trust in the
    auto-merge path over time.
11. **Hardware in the loop.** How hardware results enter the same evidence stream as software
    results once hardware arrives.
12. **Observability and tuning.** What is measured, where it is stored, and what the owner looks
    at to tune the product definition, the factory, and cost and speed.
13. **Security and safety of the factory itself.** Sandboxing, secrets, prompt injection, and
    what an agent can never do.
14. **Generic versus product-specific.** Where the line sits, and what copying the factory to a
    PACT-specific repository involves.
15. **Bootstrapping.** A phased build plan for the factory, with an exit test for each phase, and
    the point at which the factory starts building PACT.

## 7. How to work

- Research current practice on the web (agentic software factories and "dark factory" reports,
  spec-driven development, agent harness design, formal verification for Python, deterministic
  simulation testing, flight-software assurance standards). Prefer primary sources. Cite what you
  rely on, with URLs, and separate what a source reports from what you infer.
- Prefer a design the owner can run alone on $8k over one that is ideal in theory.
- Be concrete. Name tools, file formats and decision rules. Where you choose between
  alternatives, say what you rejected and why in one or two sentences.
- State every assumption you make about the owner's intent. The owner wants to be consulted, so
  every choice that is properly theirs goes in the "Decisions for the owner" section with options
  and your recommendation, instead of being settled silently.
- Do not modify anything outside your own output directory.

## 8. Deliverable

One Markdown file, `design.md`, in the output directory named in your task. Structure:

1. Summary (one page: the design in brief and the five choices that most shape it).
2. Answers to the fifteen questions in section 6, in that order.
3. Cost model against the $8k budget.
4. Risks and failure modes of this design, most serious first.
5. Decisions for the owner (each with options, your recommendation, and what it changes).
6. Assumptions made.
7. Disagreements with the brief, if any.
8. Sources.

Write for a reader who has not seen this brief. Define terms on first use.
