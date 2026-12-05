# Domain Docs

How agents and maintainers should consume FOCUS domain documentation when exploring the codebase.

## Before exploring, read these

- **`CONTEXT.md`** at the repo root: canonical domain vocabulary and boundaries.
- **`docs/adr/`**: read ADRs relevant to the area you are about to work in, checking each ADR's `status` (`accepted` vs `superseded`) and any amendment notes at the top.

## Repository layout

This is a single-context repository (see `docs/project-structure.md` for full runtime paths):

```text
/
├── CONTEXT.md
├── docs/adr/
├── .agents/core/     # Deterministic Core & parser adapters
├── host/             # Local Web Host, prompts & AI backend adapters
└── ui/               # React/TypeScript reader & standalone workbench
```

## Use the glossary's vocabulary

When your output names a domain concept, use the term as defined in `CONTEXT.md`. Don't drift to synonyms the glossary explicitly avoids.

## Flag ADR conflicts

If your planned change or an existing doc contradicts an accepted ADR, surface the conflict explicitly rather than silently overriding it.
