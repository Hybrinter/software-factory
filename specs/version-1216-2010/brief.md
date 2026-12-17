# Brief: a version string

Add `VERSION = "0.2.0"` in a new module `src/quadlab/version.py`. Nothing else.

## Acceptance

| ID | Statement | Kind | Threshold | What the check asserts |
| --- | --- | --- | --- | --- |
| V1 | The package states its version | exact | exact | `quadlab.version.VERSION` equals `0.2.0` |

## Blast radius

Nothing existing changes and nothing is deleted.

## Components

| Name | Paths | Rows | Depends on |
| --- | --- | --- | --- |
| version | `src/quadlab/version.py` | V1 | nothing |
