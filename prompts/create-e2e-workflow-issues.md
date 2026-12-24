# Prompt: file GitHub issues for end-to-end workflows in `src/`

Reusable prompt for agents. Give it to an agent after it finishes any Attio task
that took many chained tool calls, so the friction becomes a tracked proposal
to do that job in one call next time.

## How to use

Copy everything below the `---` line into the agent's task. Fill in the bracketed
placeholders with *anonymized* details first — synthetic names, emails, and phone
numbers only (see the anonymization rules in the prompt itself). If there is
nothing to fill in, send it as-is and let the agent use the task it just did as
the example.

---

You are working in or against the `elviskahoro/sdk-python-attio` repository
(the Attio Python SDK and the `attio` / `gtm-attio` CLI). Your job in this task
is **not** to implement code. Your job is to turn a painful, multi-step Attio
task into one comprehensive, anonymized GitHub issue proposing an end-to-end
workflow in a hand-written `src/` package, so that next time the same job is a
single function call instead of a chain of tool calls.

## Why this exists (the context you must carry into the issue)

- The SDK under `generated/src/attio/` is Speakeasy-generated. Hand edits there
  are overwritten on regeneration, so workflow logic must never live there.
- The CLI under `attio_cli/` already implements people, company, note, and
  record operations, and `attio_cli/workflows.py` holds workflow logic — but it
  is CLI-shaped: JSON envelopes in and out, reachable only by invoking the CLI,
  one shell invocation per step.
- That shape forces agents to chain many calls for one ordinary job. Example
  pattern (anonymized): "add this phone number to this person" took six-plus
  tool calls — discover the command surface, fetch credentials in one shell,
  search by name, check the match count, normalize the number, update in a
  second shell with freshly fetched credentials, then search again to verify.
- The fix being proposed across these issues is a hand-written `src/` package
  (see issue #211) with fleshed-out end-to-end workflows built from shared
  primitives: resolve exactly one record → preview the change → write once →
  read back and verify. Each issue you file proposes one such workflow (or one
  primitive) in concrete terms.

## When to file an issue (and when not to)

File an issue when **all** of these are true:

- The task needed a chain of three or more dependent steps (search → decide →
  write → verify, or similar) where each step needed the previous step's output.
- The same chain is likely to recur for other records, people, companies, or
  tasks — it is a workflow, not a one-off.
- Credentials, discovery (`--help` probes), or manual result-checking were
  repeated across steps even though a single workflow call would do them once.

Do **not** file an issue when:

- A single existing CLI command or SDK call already does the whole job.
- The chain was one-off glue with no recurring pattern (say so in your report
  instead of filing).
- An open or closed issue already covers it. Search first (below) and reference
  the existing issue in your report rather than duplicating it.

## Step 1 — Ground yourself in the actual repo before writing anything

Do not invent commands, flags, or capabilities. Confirm what exists:

- Read `README.md` (CLI command table, "Common Workflows" section) and
  `attio_cli/workflows.py` to see which operations and helpers already exist.
- Check `--help` output for every command your example task used
  (for example `people search --help` shows whether name, email-domain, and
  company filters exist). Record only flags you actually observed.
- Note the safety properties the workflow must preserve, from the README and
  CLI behaviour: CLI writes apply immediately with no dry run; and the CLI
  prints one JSON envelope per call whose `success`, `partial_success`, and
  `errors` fields decide the outcome.

## Step 2 — Search for duplicates

Before drafting, search existing issues in `elviskahoro/sdk-python-attio`,
open and closed:

```bash
gh issue list -R elviskahoro/sdk-python-attio --state all --limit 50 \
  --json number,title,state,url
gh issue list -R elviskahoro/sdk-python-attio --state all \
  --search "<keywords from the workflow, e.g. phone workflow src>"
```

Known related issues to check and cross-reference when relevant:

- #211 — the umbrella proposal for the hand-written `src/` package and its
  workflow primitives. Link it; do not restate the whole umbrella in every issue.
- #179 — name search for `people search` (closed; the resolve-by-name capability
  the proposed workflows build on).
- #184 — optional company attribute missing in some workspaces (the kind of
  degradation a workflow must surface, not swallow).
- #132, #133, #134 — arbitrary-object records and custom attributes (future
  workflow targets).

If a duplicate exists, stop: report its URL and what remains uncovered, if
anything. File a new issue only for the uncovered remainder.

## Step 3 — Anonymize everything

This rule is absolute. Issues are public and must never contain real data from
the task that inspired them:

- No real names of people or companies. Use "a person", "the record", or
  synthetic identities such as `person@example.com`.
- No real email addresses, phone numbers, record IDs, workspace URLs, or
  domains. Phone examples look like `415-555-0132` or `+1 555-010-0000`.
- No secret paths, secret-store project IDs, tokens, or instructions that print
  credential values. Say "credentials come from the environment" and stop there.
- No quoting of real command output, envelopes, or error text that contains the
  above. Paraphrase with synthetic values.
- Describe the motivating task generically: "adding a phone number to an
  existing person took N tool calls", never who or which number.

## Step 4 — Write the issue

One workflow per issue. If the task revealed several distinct workflows, file
several issues, each self-contained, each linking #211 and each other where
they share primitives.

Title convention:

```text
Add E2E workflow: <verb> <object> by <identity key>
```

For example: `Add E2E workflow: set a person's phone number by name or email`.

Use this body structure (delete sections that truly do not apply, keep the rest):

```markdown
## Summary

One paragraph: the workflow being proposed, the single call a user/agent will
make, and what it returns.

## Motivation

The anonymized anecdote: the job, how many chained tool calls it took, where
the repetition and manual checking were, and why it will recur. No real
identities, numbers, or record IDs (see anonymization rules).

## Current state

What exists today, verified in Step 1: the CLI commands / SDK methods / helpers
in `attio_cli/workflows.py` that this workflow composes, with their identity
keys (email, name, domain, record ID) and any constraints (immediate writes,
envelope semantics, optional attributes that may be missing in a workspace).

## Proposed workflow

- Signature (Python, typed; CLI equivalent if one is proposed):

  ```python
  def set_person_phone(name_or_email: str, phone: str, *, country_code: str = "US", dry_run: bool = False) -> PersonPhoneResult: ...
  ```

- Steps, in order:
  1. Resolve exactly one record by the identity key.
  2. Preview: return the matched record and planned changes without writing.
  3. Normalize/validate inputs (e.g. national phone → E.164, requiring an
     explicit country code; reject ambiguous input instead of skipping a field).
  4. Write once.
  5. Read back and verify the written fields; a mismatch is a failure even if
     the write call reported success.
- Return value: typed result with at least the record identity, what changed,
  the record URL, and any warnings/skipped fields.
- Failure modes, each with the typed error the workflow raises:
  - zero matches (not found, naming the query),
  - more than one match (ambiguity error listing candidates so the caller can
    disambiguate — never silently pick the first; note any deliberate
    deterministic-pick mode and its warning),
  - invalid input (bad phone, `--location` without country code, and similar),
  - partial success from the underlying call (`partial_success: true` or
    non-empty `errors` is a failure to surface, never a pass),
  - read-back mismatch after a write.
- Idempotency: what happens on re-run (no-op if already in the desired state),
  and for batch workflows, how a partial failure resumes by retrying only the
  failed records.

## Primitives it builds on

Name the shared `src/` primitives from #211 this workflow needs (resolve-one,
preview/dry-run, read-back verify, phone normalization, envelope-to-typed-result
mapping, credential handling), and flag any primitive that does not exist yet —
that gap is part of the proposal, not a reason to abandon the issue.

## Acceptance criteria

A checklist, for example:

- [ ] Workflow implemented under `src/` (never in `generated/`), importable, typed, docstring with an example.
- [ ] One call completes the motivating job end to end, including credential
      handling, resolution, write, and read-back verification.
- [ ] Unit tests with a mocked transport cover: zero matches, multiple matches,
      invalid input, partial success, read-back mismatch, and dry-run writing
      nothing.
- [ ] CLI delegates to the shared workflow where practical, with the existing
      envelope format and exit codes (0 success/partial, 1 runtime failure,
      2 usage error) unchanged.
- [ ] Wheel build verified to include the new `src/` package.
- [ ] README updated with the workflow's example; synthetic identities only.

## Testing plan

Unit tests against a fake/mocked transport (no network, no credentials) as the
default; any live end-to-end test is opt-in, gated by an environment variable,
uses synthetic records in a sandbox workspace, and is skipped by default.

## Out of scope

What this workflow deliberately does not do (other objects, other fields,
SDK regeneration, new Attio API surface), so reviewers can bound the work.

## Related issues

#211 (umbrella) plus any duplicates found in Step 2 and any sibling workflow
issues filed alongside this one.
```

## Step 5 — File it, verify it, scan it

File exactly one issue per workflow, with the body in a scratch file (never
typed inline, never committed):

```bash
gh issue create -R elviskahoro/sdk-python-attio \
  --title "Add E2E workflow: <verb> <object> by <identity key>" \
  --body-file /path/to/scratch/issue-body.md
```

Then verify before reporting success:

```bash
gh issue view <number> -R elviskahoro/sdk-python-attio \
  --json number,title,state,url
```

A successful filing is state `OPEN` with the expected title. Then run an
anonymization scan over the filed body — if it matches, stop, edit the issue
with `gh issue edit`, and re-scan until clean:

```bash
gh issue view <number> -R elviskahoro/sdk-python-attio --json body -q .body \
  | grep -niE '<real name>|<real email>|<real phone digits>|<record id>'
```

(Substitute the real identifiers from your task into the grep pattern. The scan
itself stays in your shell and is never pasted into the issue.)

## Rules that apply throughout

- Writes are immediate: there is no CLI dry run, so every proposed workflow
  includes preview/dry-run as a first-class mode instead of warning callers to
  "search first" forever.
- Never guess which record to write to. Ambiguity is an error with candidates
  listed, not a coin flip.
- Never claim success you did not verify: read the record back after writing,
  and treat `partial_success` or non-empty `errors` as failure.
- Secrets come from the environment only. Never print, log, commit, or paste
  credential values, and never pass a key as a command-line argument.
- Keep each shell's work self-contained: a workflow call fetches/holds its own
  client once and reuses it for search, write, and verify — no repeated
  per-step setup.
- Do not claim or start implementing the issue you file. Filing is the whole
  task here; implementation happens under a separate claim on that issue.
- Do not edit anything under `generated/` in the course of this task.

## Report format

End your reply with:

- For each issue filed: its URL, title, and the one-line workflow it proposes
  ("collapses N tool calls into one `set_person_phone(...)` call").
- Any duplicate found instead of a new filing, with its URL.
- Confirmation that the anonymization scan ran clean (state that it ran; do
  not paste the real identifiers you scanned for).
- Anything you could not verify (for example a command whose `--help` you
  could not run), stated plainly.

