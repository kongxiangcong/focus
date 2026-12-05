# Triage Labels & Ticket Statuses

Local Markdown tickets in `.scratch/<feature>/issues/` record both triage roles and execution lifecycle states in their `Status:` header.

## Triage roles

| Label             | Meaning                                  |
| ----------------- | ---------------------------------------- |
| `needs-triage`    | Maintainer needs to evaluate this issue  |
| `needs-info`      | Waiting on reporter or field evidence    |
| `ready-for-agent` | Fully specified, ready for an AFK agent  |
| `ready-for-human` | Requires human implementation            |
| `wontfix`         | Will not be actioned                     |

## Execution states

Once a ticket is picked up or finished, `Status:` transitions to an execution state:

- `claimed`: actively being worked on.
- `resolved` / `done`: completed and verified (historical tickets use both spellings; keep existing values intact).
