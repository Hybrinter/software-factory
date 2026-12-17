# Brief: Tidy quadlab: remove _legacy, share panel validation

Request #52. Kind: refactor.

One component does the whole refactor. It deletes `src/quadlab/_legacy.py`, which nothing in `src`, `tests`, `docs` or `README.md` imports or mentions. It adds `src/quadlab/_validate.py` with `_check_panels(n: int) -> None`, and `trapezoid` calls that helper in place of its inline `if n < 1: raise ValueError("n must be at least 1")`.

Behaviour does not change: same exception type, same message, raised before `f` is called. `src/quadlab/__init__.py`, the public names (`["trapezoid"]`), all existing tests and all protected files stay untouched. There are no acceptance rows; the rule is that `lint`, `tests` and `props` stay green.

## Acceptance

A refactor changes no behaviour, so it has no new check to pass. Its rule is that every existing check stays green and no existing test changes, apart from those listed under the blast radius. The change may be at most 60 lines outside tests.

## Questions, and the defaults taken

The plan below assumes each default. Reply on this pull request to change one.

1. Should the builder add a small unit test for `_check_panels` (a new file, e.g. `tests/unit/test_validate.py`)? Options: Yes: a new test file asserting it raises ValueError with message "n must be at least 1" for n=0 and n=-1 and returns None for n=1; No: rely on the existing tests only. **Default taken: Yes: a new test file asserting it raises ValueError with message "n must be at least 1" for n=0 and n=-1 and returns None for n=1.**

## Assumptions

- "Same message" means the exact string "n must be at least 1", and the condition stays exactly `n < 1` with no added type checking.
- The helper is imported with an absolute import (`from quadlab._validate import _check_panels`), matching the style of `__init__.py` and ruff's import-sorting rule.
- `_check_panels` is not added to `quadlab.__all__` or re-exported; rules import it from `quadlab._validate` directly.
- `midpoint` in `_legacy.py` is removed outright with no deprecation shim. A search of `src`, `tests`, `docs`, `README.md` and `scripts` found no reference to `_legacy` or `midpoint` outside the file itself.
- `docs/notes.md` and `README.md` need no update; neither mentions `_legacy` or validation.

## Interfaces

New module `src/quadlab/_validate.py` (private, not exported from `quadlab/__init__.py`):

```python
def _check_panels(n: int) -> None:
    """Raise ValueError if `n` is not a valid number of panels."""
    if n < 1:
        raise ValueError("n must be at least 1")
```

- The condition is exactly `n < 1` and the message exactly `"n must be at least 1"`. No type checks, coercion or extra conditions are added, so unusual inputs (bool, float, NaN, non-comparable types) behave as they do today.
- Returns `None` when `n >= 1`.

`src/quadlab/trapezoid.py`: signature `trapezoid(f, a, b, n) -> float` and docstring unchanged. The first statement of the body becomes `_check_panels(n)`, imported with `from quadlab._validate import _check_panels`. It runs before `f` is evaluated and before `h` is computed. The arithmetic (`h`, the summation loop and its order, `total * h`) is left byte-for-byte as it is, so results are bit-identical.

`src/quadlab/_legacy.py`: deleted, including `midpoint`. No replacement and no re-export.

## Blast radius

- Deleted or rewritten: `src/quadlab/_legacy.py`
- New dependencies: nothing
- Existing tests that will change: nothing

No existing test is changed or deleted, and no protected file needs to change. `src/quadlab/__init__.py` is deliberately outside the component's paths. Expected size is about 20 changed lines outside tests (6 deleted in `_legacy.py`, about 8 added in `_validate.py`, about 4 changed in `trapezoid.py`); the cap of 60 leaves margin.

Overlap with `add-composite-simpson-s-rule-50`: this plan does not touch `src/quadlab/__init__.py`, which that feature most likely edits, so the two should not collide on files. If the Simpson work also edits `src/quadlab/trapezoid.py` or creates its own `src/quadlab/_validate.py`, the two would conflict and whichever lands second must rebase. If Simpson lands first with its own inline `n` check, switching it to `_check_panels` is not part of this request.

## Components

| Name | What it is | Paths | Rows | Depends on |
| --- | --- | --- | --- | --- |
| validation-tidy | Delete `_legacy.py`, add `_validate._check_panels`, and make `trapezoid` call it with no behaviour change. | `src/quadlab/_validate.py`, `src/quadlab/trapezoid.py`, `src/quadlab/_legacy.py` | - | nothing |
