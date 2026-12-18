# CI Code Quality — Phase 1

Date: 2026-07-24
Status: Approved

## Goal

Add ruff (lint + format) and yamllint to the existing CI workflow to improve the quality of the Python and YAML code.

## Approach

Permissive configuration (`continue-on-error: true`) — the tools report problems without blocking the merge. Each successive phase tightens the tolerance.

## Files to create

| File | Content |
|---------|---------|
| `ruff.toml` | Ruff configuration (rule selection, permissive) |
| `.pre-commit-config.yaml` | pre-commit hooks (created now, enabled in phase 3) |

## Files to modify

| File | Change |
|---------|------------|
| `.github/workflows/validate.yml` | Add a parallel `quality` job |

## Ruff configuration (`ruff.toml`)

```toml
target-version = "py313"
line-length = 100

lint.select = ["F", "E", "W", "I", "N", "UP", "YTT"]

lint.ignore = [
    "E501",  # line-too-long — handled by ruff format
    "E741",  # ambiguous-variable-name — too many existing single-letter vars
]

[format]
quote-style = "double"
indent-style = "space"
docstring-code-format = false
```

## New CI job: `quality`

```yaml
quality:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.13"
      - run: pip install ruff yamllint
      - run: ruff check --output-format github
        continue-on-error: true
      - run: ruff format --check
        continue-on-error: true
      - run: yamllint .github/ hacs.json
        continue-on-error: true
```

## Later phases

| Phase | Content | Blocks the merge? |
|-------|---------|-------------------|
| 1 | Ruff + yamllint | No (warnings) |
| 2 | MyPy | No (permissive) |
| 3 | Enable pre-commit | No |
| 4 | reviewdog for PR comments | No |
| 5 | ⬆️ Switch everything to `continue-on-error: false` | Yes |
