# Factory sandbox: quadlab

This branch is a stand-in for a target repository's `main`. It shares no history with the
factory's own `main` branch. The factory's rulesets, gate and agents are exercised here and on
`sandbox/feature/**`, so tests never touch the factory's code.

`quadlab` is a deliberately small numerical package: quadrature rules with unit tests,
property tests and a repository contract in `.factory/repo.yaml`.

Do not base real work on this branch.
