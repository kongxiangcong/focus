# Issue tracker: Local Markdown

Issues and specs for this repo live as markdown files in `.scratch/`.

## Conventions

- One feature per directory: `.scratch/<feature-slug>/`
- The spec is `.scratch/<feature-slug>/spec.md`
- Implementation issues are one file per ticket at `.scratch/<feature-slug>/issues/<NN>-<slug>.md`, numbered from `01`, never a single combined tickets file
- A `Status:` line near the top records the ticket's current state, which may be a triage role (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix` — see `triage-labels.md`) or an execution state (`claimed`, `resolved`, `done`). Preserve historical spellings in completed tickets rather than bulk-rewriting them.
- Comments and conversation history append to the bottom of the file under a `## Comments` heading

### Examples from existing tickets

- **Open / blocked on external evidence**: `.scratch/focus-translation-recovery-and-methods-refactor/issues/02-recovery-diagnostics.md` stays `Status: needs-info` because real-workspace copy verification is still unchecked.
- **Dependency gating**: when a ticket has `Blocked by: NN, NN`, it is ready to claim only after every referenced ticket reaches `resolved` or `done`.

## When a skill says "publish to the issue tracker"

Create a new file under `.scratch/<feature-slug>/` (creating the directory if needed).

## When a skill says "fetch the relevant ticket"

Read the file at the referenced path. The user will normally pass the path or the issue number directly.

## Exploration maps and child tickets

For multi-step investigations tracked with a map:

- **Map**: `.scratch/<effort>/map.md` (Notes / Decisions-so-far / Fog).
- **Child ticket**: `.scratch/<effort>/issues/NN-<slug>.md`, numbered from `01`, with the question in the body. A `Type:` line records the ticket type (`research`/`prototype`/`grilling`/`task`); a `Status:` line records `claimed`/`resolved`.
- **Blocking**: a `Blocked by: NN, NN` line near the top. A ticket is unblocked when every file it lists is `resolved` or `done`.
- **Frontier**: scan `.scratch/<effort>/issues/` for files that are open, unblocked, and unclaimed; first by number wins.
- **Claim**: set `Status: claimed` and save before any work.
- **Resolve**: append the answer under an `## Answer` heading, set `Status: resolved`, then append a context pointer (gist + link) to the map's Decisions-so-far in `map.md`.
