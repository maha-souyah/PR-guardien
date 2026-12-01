# Contributing Guidelines

Thank you for contributing! Please follow these rules. **PR Guardian** checks
them automatically before you open a Pull Request (`python pr_guard.py`).

## 1. Branches
1.1 Never commit directly to `main`.
1.2 Name branches `<type>/<short-kebab-description>`, e.g. `feat/add-login-form`.
    Allowed types: feat, fix, docs, chore, refactor, test, perf.

## 2. Commits
2.1 Use [Conventional Commits](https://www.conventionalcommits.org):
    `type(scope): lowercase description` (max 72 characters).
2.2 No "WIP", "fixup!", "tmp" commits: squash them before opening the PR.
2.3 Rebase on `main`; do not create merge commits in your branch.

## 3. Code
3.1 One PR = one purpose. Do not mix unrelated changes (refactor + feature).
3.2 Naming: descriptive names in English; `snake_case` for Python functions and
    variables, `PascalCase` for classes. No one-letter names except loop indexes.
3.3 Every public function or class has a docstring explaining what it does.
3.4 No debug leftovers (`print`, `console.log`, `debugger`, `breakpoint()`).
3.5 `TODO` / `FIXME` must reference an issue: `TODO(#123): ...`.
3.6 Handle errors explicitly; never use a bare `except:`.

## 4. Tests
4.1 Every change to `src/` comes with a new or updated test in `tests/`.
4.2 Tests must actually exercise the changed behaviour.

## 5. Documentation
5.1 Update `README.md` when behaviour visible to users changes.
5.2 Add an entry to `CHANGELOG.md` under `## [Unreleased]` for every `feat`,
    `fix` or `perf` change.

## 6. Security
6.1 Never commit secrets, API keys, passwords, `.env` files or private keys.
6.2 No files larger than 500 KB (use Git LFS).

## 7. Pull Requests
7.1 The PR title follows Conventional Commits.
7.2 The description uses the template with the sections
    `## Summary`, `## How to test` and `## Related issue`.
7.3 Keep PRs small: ideally under 400 changed lines and 20 files.
