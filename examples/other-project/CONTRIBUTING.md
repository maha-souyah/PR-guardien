# How to contribute to Orbit

We love pull requests! A few house rules keep the history clean.

## Workflow
- Fork the repository and create your branch from `master`.
- Branch names start with `feature/` or `bugfix/`, for example `feature/csv-export`.
- Open your pull request against `master`.

## Commit messages
Write short, imperative commit messages (no prefix needed), 50 characters max
for the first line, e.g. `Add CSV export button`.

## Tests
Every bug fix or new feature must include tests. Run `npm test` before pushing.

## Changelog
Add a line to `CHANGES.md` describing your change.

## Pull request description
Fill in the template: `### Description` and `### Checklist`.

## Assets
Do not commit build output (`dist/`) or images larger than 2 MB.
