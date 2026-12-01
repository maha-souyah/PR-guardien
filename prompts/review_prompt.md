# Task

Review the change below against the project's contribution guidelines.
The pull request has NOT been opened yet: your job is to catch what a
maintainer would reject, so the contributor can fix it first.

## Contribution guidelines (source of truth)

<guidelines>
{{GUIDELINES}}
</guidelines>

## The change

- Branch: `{{BRANCH}}`
- Proposed PR title: {{TITLE}}

Proposed PR description:
<description>
{{BODY}}
</description>

Commits:
{{COMMITS}}

Issues ALREADY detected by deterministic rule checks (do not repeat them):
{{ALREADY_FOUND}}

<diff>
{{DIFF}}
</diff>

# Instructions

1. Only report violations of a guideline that is actually written in the
   guidelines above. In `guideline`, quote the short name or number of that rule
   (e.g. "3.2 Naming"). Do not invent rules or give general style opinions.
2. Focus on what regexes cannot see: naming and readability rules, missing or
   outdated documentation, public functions without docstrings, a PR description
   that does not match the diff, unrelated changes mixed in (scope creep),
   missing error handling required by the guidelines, tests that do not really
   test the change.
3. `severity`: "error" = a maintainer would request changes; "warning" = should
   be improved; "info" = minor remark.
4. `file`: path (and line if known, `path:line`), or "" for the whole PR.
5. `suggestion`: one concrete action the contributor can take.
6. If the change respects the guidelines, return an empty `findings` list. It is
   fine - and expected - to find nothing on a clean change.
7. `summary`: 1-2 sentences, what the change does and whether it is ready.
8. `suggested_description`: a PR description in Markdown that follows the
   required template of the guidelines, based only on what the diff shows.
