# Factory sandbox: rootlab

This branch is a stand-in for a second target repository's `main`, in Rust. It shares no
history with the factory's own `main` branch or with the Python sandbox on `sandbox/main`.

`rootlab` is a deliberately small numerical crate: root-finding routines with unit tests,
property tests and a repository contract in `.factory/repo.yaml`. It has no dependencies, so
its checks run with no network.

Do not base real work on this branch.
