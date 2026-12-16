# Round 6 task: Fable revises the merged design

Gemini 4 Neon scored `design.md` 8/10. Its review, `gemini/round-5-review.md`, lists nine
findings and three blocking objections. They are concrete specification bugs, not changes of
direction.

## Do

1. Read `gemini/round-5-review.md` in full.
2. Check each finding against `design.md`, and against primary sources where the finding makes a
   factual claim. This applies especially to the Antigravity and Claude Code configuration paths
   and to `--setting-sources user` versus `disableAllHooks`.
3. Edit `docs/council/design.md` **in place** to fix every finding you agree with. Keep the
   structure.
   - Limit net growth to about 800 words. Prefer fixing the YAML example and the rules over
     adding prose.
   - Update the council record (section 6) with one line for this round.
   - Update the date line to say the design was revised after round 5.
4. Write `fable/round-6-response.md` (at most about 800 words) containing:
   - one line per finding: fixed (with section), or declined with a one-sentence reason;
   - your score table for the revised `design.md` on the brief's rubric;
   - your remaining blocking objections, or "none".

## Rules

Write only those two files. Do not commit, and do not start subagents.
