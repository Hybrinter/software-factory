# Owner answers to the round 1 questions

Date: 2026-12-16. The owner's reply, quoted exactly:

> Use primarily python for the server side. This is repo agnostic so we're just discussing how
> this factory would work here. By verification, I mean the repo is configured with checks to
> ensure that it means the design properly, so this factory only needs to respect those checks.
> If other languages are required to implement this factory, then that's ok. The kinds of
> projects will be varied but they'll be mostly focused on scientific/engineering analysis with
> some general use cases. I have a Claude Max 5x and Google AI Pro where you can use everything
> from it. I'll write the design features in github

## Chair's reading, question by question

Questions refer to `round-1-owner-questions.md`, at the Git tag `archive/phases-0-5`.

| Q | Topic | Answer | Source |
| --- | --- | --- | --- |
| — | Factory's own language | **Python** for the factory server (daemon, gate, orchestration). Other languages are allowed where the factory genuinely needs them. | Owner |
| 1 | Languages of target projects | **Not fixed. The factory is repo-agnostic.** It must not assume a language or a verification toolchain. | Owner |
| — | What "verification" means | **Each target repository carries its own checks** (static analysis, property tests, formal verification, whatever that repo configures) that establish the code meets its design. **The factory's job is to respect those checks**, not to supply a per-language verification stack. | Owner |
| 2 | Kinds of project | **Varied, mostly scientific and engineering analysis, some general use.** | Owner |
| 3 | Approve the plan before coding | Not answered. **Default: always approve the brief first (two gates per feature)**, with an opt-out a request can carry. | Default |
| 4 | Where finished work lands | Not answered. **Default: wait for owner approval at first; a project may switch to land-first once its spot checks stay clean.** | Default |
| 5 | Who uses it, on whose subscriptions | Not answered. **Default: only the owner for now**, with a per-person credential boundary so others can join on their own credentials later. | Default |
| 6 | Plans and share | **Claude Max 5x and Google AI Pro. The factory may use all of both.** Privacy not answered: **default, consumer terms are acceptable.** | Owner + default |
| 7 | Paid fallback | Not answered. **Default: none; the factory waits for the next window.** | Default |
| 8 | GitHub plan | Not answered. **Default: GitHub Pro on the personal account.** | Default |
| 9 | Where it runs | Not answered. **Default: WSL2 on the owner's daily-driver Windows 11 PC.** | Default |
| 10 | How features are designed | **Written, in GitHub.** No live-session `/design` path is required. | Owner |
| 11 | Evidence for outside reviewers | Not answered. **Default: an opt-in audit profile per project.** | Default |

## What this changes (chair's reading)

1. **The verification stack moves out of the factory and into each repository.** Both round 1
   positions built per-language tool tiers (Hypothesis, Kani, Verus, CrossHair, mutation testing)
   into the factory. Under the owner's answer, those belong to the target repository's own
   configuration. The factory must instead define how it *discovers and respects* a repository's
   checks, how it keeps agents from weakening them, and what it does when a repository's checks
   are thin. Whether the factory should still add per-feature contracts and properties to the
   repository's test suite (and who writes them) is a design question for the council.
2. **Repo-agnostic is a hard requirement.** Per-project setup should be close to "point the
   factory at a repository that declares its checks".
3. **Scientific and engineering analysis** is the main workload: numerical code, data pipelines,
   simulations, reports. Correctness is often numerical (tolerances, convergence, conservation
   laws, reference results) and some outputs are analyses, not software features.
4. **Quota is small.** Max 5x and AI Pro are the lower-middle tiers. The full allowance is
   available to the factory, but throughput must be planned around it.
5. **Intake is written in GitHub only.**
