# Round 1 Clarifying Questions for the Owner (Gemini 4 Neon)

Ordered from highest to lowest impact on the architecture.

---

### 1. Multi-user access and subscription authentication
- **Question:** Will other engineers trigger factory runs using your personal Claude and Gemini subscriptions, or will each engineer authenticate with their own subscription, API key, or team plan?
- **Why it matters:** Both Anthropic's Claude Code legal terms and Google's consumer AI terms prohibit pooling or intermediating one individual subscription across multiple users, and assume ordinary individual use. If multiple engineers share one factory, the runtime must either isolate and route per-engineer credentials, use pay-as-you-go API keys / Team plans for shared 24/7 execution, or restrict subscription-backed runs strictly to your own work.
- **Options:**
  - Only I run the factory for now (my personal Claude and Gemini subscriptions); other engineers come later.
  - Each engineer connects their own Claude/Gemini subscription or personal API key, routed per GitHub author.
  - Use pay-as-you-go API keys or Team/Enterprise plans for shared 24/7 agent runs, keeping personal subscriptions for interactive design work.
- **Default:** Owner-only execution on your personal subscriptions for v1, designed with a clean per-actor credential boundary so per-engineer or API-key auth drops in cleanly later without a rewrite.

---

### 2. Target languages and kinds of software
- **Question:** Which programming languages and types of systems (for example, pure-Python algorithms, Python ML/NumPy pipelines, Rust services, TypeScript apps, or flight/embedded software) will the first two or three projects built with this factory use?
- **Why it matters:** Practical formal verification depends sharply on language and runtime: Rust has production-ready bounded and deductive verifiers (Kani, Verus), pure Python supports symbolic execution (CrossHair) that breaks down on C-extensions like NumPy/PyTorch, and TypeScript relies primarily on strict types plus design-level model checking (Quint/TLA+). This directly determines which verification tiers and runner images we build first.
- **Options:**
  - Python + Rust (algorithms, systems, scientific, or flight-like software, with Rust for critical cores).
  - Primarily Python (including scientific/ML stacks like NumPy/PyTorch).
  - Mixed web/backend stack (TypeScript, Python, or Go).
  - Rust-first for core verified components, with thin Python/TS wrappers.
- **Default:** Python + Rust (consistent with your PACT background), built behind a pluggable per-language verifier interface so TypeScript or Go templates can be added later.

---

### 3. Upfront plan approval versus fire-and-forget intake
- **Question:** After you submit a bold feature description, do you want to review and approve a short agent-drafted design and contract before agents start writing code, or do you want agents to proceed on their own and only ask for your review once the entire feature is built?
- **Why it matters:** Formal verification and property testing only guarantee code matches a *contract*, not unstated intent. Requiring a brief upfront contract approval ("two-gate" loop) prevents burning days of subscription quota verifying the wrong behavior, while skipping upfront approval ("one-gate" loop) maximizes fire-and-forget convenience at the cost of more wasted runs and weaker trust in auto-merged components.
- **Options:**
  - Two-gate: approve a short 1-page plan/contract upfront, then review the completed feature before merging to `main`.
  - Adaptive: skip upfront approval for small/clear requests, require it for bold or ambiguous features.
  - Strictly one-gate: only notify me once the full feature is built and ready for high-level review.
- **Default:** Two-gate (with an optional `/auto-approve-plan` override you can include in a feature request), because locking human-approved contracts before dark coding is the safest foundation for trustworthy auto-merge.

---

### 4. Subscription tiers and repository data privacy
- **Question:** Which specific Claude and Gemini subscription tiers do you currently have (e.g., Claude Pro vs. Max 5x/20x; Google AI Pro vs. Ultra), and are your target repositories allowed to be processed under consumer subscription privacy terms?
- **Why it matters:** Subscription tier sets realistic 24/7 concurrency and batch sizes against 5-hour rolling and weekly caps (Pro tiers saturate in 1–2 complex components; Max/Ultra sustain overnight multi-component runs). Additionally, consumer subscriptions do not provide the zero-training or compliance guarantees of Workspace/Enterprise/API agreements, which may block use on proprietary or NASA/flight-sensitive repositories.
- **Options:**
  - Claude Max (5x or 20x) + Google AI Pro/Ultra; consumer privacy terms are acceptable for these projects.
  - Claude Pro + Google AI Pro; consumer privacy terms are acceptable.
  - Mixed sensitivity: some projects are fine on consumer plans, while sensitive projects (e.g., flight/proprietary code) require API/Enterprise non-training terms.
- **Default:** Claude Max + Google AI Pro/Ultra with consumer terms allowed by default, plus a per-project `privacyTier` setting in `factory.yaml` that can force API/Enterprise credentials for sensitive repos.

---

### 5. GitHub account type and plan tier
- **Question:** Will the target repositories live as private repos under a personal GitHub Free/Pro account or a GitHub Organization (Free, Team, or Enterprise), and are you willing to use GitHub Pro or Team ($4/user/month) if needed?
- **Why it matters:** GitHub blocks server-side Rulesets and native Auto-merge on private repositories on the Free tier (and limits native Merge Queues to Enterprise Cloud). On GitHub Pro/Team, GitHub itself enforces that `main` requires human sign-off while verified component PRs auto-merge; on GitHub Free private repos, all merge enforcement must live inside our local daemon instead.
- **Options:**
  - Personal GitHub Pro ($4/month) private repositories.
  - GitHub Organization on Team ($4/user/month) private repositories.
  - GitHub Free private repositories (stay at $0/month).
  - Public repositories (where Rulesets and Auto-merge are free).
- **Default:** Personal GitHub Pro private repositories, enabling server-side GitHub Rulesets and Auto-merge while the home daemon handles serialized merge queueing.

---

### 6. Home PC setup: daily-driver Windows machine vs. dedicated box
- **Question:** Will the 24/7 factory run on your daily-driver Windows 11 PC, or on a separate dedicated home machine (Linux or Windows) or VM?
- **Why it matters:** Running autonomous agents, Docker containers, and CPU/RAM-heavy formal verifiers (Z3, Kani) 24/7 on a daily-driver Windows PC requires strict memory/CPU caps, Windows Update/sleep hardening, and tighter credential isolation so a runaway verifier or sandbox bug cannot disrupt your workstation or access personal files.
- **Options:**
  - My daily-driver Windows 11 PC (needs quiet background caps and strong isolation).
  - A dedicated home PC / mini-server that can run Linux (or dedicated Windows) 24/7.
  - A local VM (e.g., Hyper-V Linux VM) running on my Windows 11 PC.
- **Default:** Daily-driver Windows 11 PC running the factory inside WSL2 (Ubuntu) + Docker with strict `.wslconfig` CPU/RAM caps, `--network=none` build containers, and crash-resumable SQLite state.

---

### 7. Where auto-merged components land (`feature/*` vs. `main`)
- **Question:** Should verified small components auto-merge onto a feature branch until you approve the completed feature, or should they auto-merge directly onto `main` behind feature flags/unused modules?
- **Why it matters:** Accumulating auto-merged components on a `feature/<name>` branch keeps `main` 100% human-approved with simple GitHub Rulesets, at the cost of rebasing when concurrent features overlap. Auto-merging directly to `main` lets parallel features immediately reuse new components, but means `main` continuously changes without human sign-off and requires more complex path-based protection rules.
- **Options:**
  - Components auto-merge to `feature/<name>`; I approve one `feature/<name> -> main` PR per feature.
  - Isolated components auto-merge directly to `main`; I approve only the final feature wiring PR.
  - Hybrid: standalone reusable library components auto-merge to `main`; feature-specific work stays on `feature/<name>`.
- **Default:** Components auto-merge to `feature/<name>` and only the completed feature PR lands on `main`, giving the cleanest trust boundary and simplest GitHub Ruleset enforcement.

---

### 8. Level of external assurance / audit evidence needed
- **Question:** Do the projects using this factory only need high internal engineering confidence, or do some projects also need formal traceability and audit artifacts (such as requirements-to-verification matrices for external reviewers like NASA)?
- **Why it matters:** External assurance requires persistent requirement IDs, pinned verifier versions, immutable signed verification bundles, and strict change control on specs. Internal engineering confidence allows lighter-weight contracts and faster iteration without compliance paperwork overhead.
- **Options:**
  - Lightweight internal confidence by default, with an opt-in strict assurance/audit mode for flight or safety-critical projects.
  - Full traceability and formal audit artifacts on every project.
  - Internal engineering confidence only (no external audit bundles needed).
- **Default:** Lightweight verification briefs by default, with an opt-in `assuranceProfile: audit` mode in `factory.yaml` that generates pinned evidence bundles and requirement traceability manifests when enabled.
