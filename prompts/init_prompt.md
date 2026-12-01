# Task

Below are the contribution guidelines of a software project. Convert them into
the settings that PR Guardian uses to check a branch automatically before a
pull request is opened.

<guidelines>
{{GUIDELINES}}
</guidelines>

# Rules

1. Only encode what the guidelines actually say. When a rule is not mentioned,
   use the relaxed value given below - never invent a constraint.
2. `base_branch`: the branch pull requests target (`main`, `master`, `develop`...).
   Default `main`.
3. `branch_types`: allowed branch prefixes before the `/` (e.g. `feat`, `fix`,
   `feature`, `bugfix`). Empty list if no branch naming convention is written.
4. `conventional_commits`: true only if commit messages must follow
   Conventional Commits or an equivalent `type(scope): subject` format.
   `commit_types`: the allowed types (default
   `feat, fix, docs, chore, refactor, test, perf, style, build, ci`).
   `subject_lowercase`: true only if the subject must start in lowercase.
   `max_subject_length`: written limit, default 72.
5. `allow_merge_commits`: false only if the guidelines ask to rebase or forbid
   merge commits; otherwise true.
   `forbidden_commit_words`: e.g. `wip`, `fixup!` if such commits must be
   squashed; otherwise empty.
6. `required_pr_sections`: the exact Markdown headings the PR description must
   contain (e.g. `## Summary`), copied verbatim. Empty if none are required.
   `min_body_length`: 80 if a description is required, otherwise 0.
7. `max_changed_lines` / `max_changed_files`: written PR size limits; defaults
   400 and 20. `max_file_kb`: written maximum file size in KB; default 500.
8. `tests_required`: true only if code changes must come with tests.
9. `changelog_required`: true only if a changelog entry is required.
   `changelog_file`: its file name (default `CHANGELOG.md`).
   `changelog_required_for`: the commit types that need an entry (e.g.
   `feat, fix`), or `["*"]` if every change needs one; empty if not required.
10. `extra_forbidden_files`: glob patterns of files the guidelines forbid to
    commit, beyond `.env`, keys, logs and `node_modules` (already covered).
11. `evidence`: for each setting you did not leave at its relaxed default,
    quote the sentence of the guidelines it comes from (short, verbatim), with
    the matching `section`.
12. `ai_only_rules`: the guidelines' rules that cannot be expressed with these
    settings (naming, documentation, code style, scope...), one short line each.
    They will be checked by the AI review.
