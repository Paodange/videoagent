# Prototype Instructions

Run the local server yourself and open the preview in the browser available to this environment. Do not give the user server-start instructions when you can run it.

Before making substantial visual changes, use the Product Design plugin's `get-context` skill when the visual source is unclear or no longer matches the current goal. When the user gives durable prototype-specific design feedback, preferences, or decisions, record them in `AGENTS.md`.

When implementing from a selected generated mock, treat that image as the source of truth for layout, component anatomy, density, spacing, color, typography, visible content, and hierarchy.

Build app UI in `src/`. Keep `.openai/hosting.json`, `worker/index.js`, `scripts/prepare-sites-build.mjs`, and `tests/sites-worker.test.mjs` intact so the same local prototype can be handed to Sites. Before a Sites handoff, run `npm run build` and `npm run test:sites`; the build must leave `dist/client/index.html`, `dist/server/index.js`, and `dist/.openai/hosting.json`.

## Confirmed product decisions

- Keep `AI 创作` conversation-first: one `生成视频` action automatically scans and analyzes uncached materials before narrative planning and preview generation.
- Show high-level real-time execution progress in the conversation; do not expose private model reasoning or ask whether to exclude unanalyzed materials.
- Keep the conversation composer and primary action fixed while the message area scrolls independently.
- Put material status, transcript correction, preview, and clip editing in a separate `素材工作区` page.
- Keep an independent material analysis action in `素材工作区`; it scans first, reports per-file progress, and refreshes transcripts without starting video generation.
- Preserve the current SuperAgent blue-and-white visual language and use the confirmed generated mocks as the layout source of truth.
- Treat creation settings as optional prompt-building shortcuts: never rewrite the user's natural-language requirement automatically; only generate a local requirement draft after an explicit click, and require replace-or-append confirmation when text already exists.
- Treat `素材库` as a persistent catalog grouped by registered source folders; opening it should immediately show every previously indexed video without forcing a rescan.
- Keep missing or changed files visible with explicit recovery states, retain their analysis metadata, and offer folder relinking instead of silently deleting records.
- Treat `本次创作素材` as a temporary basket chosen from one source folder; the confirmed video IDs must constrain AI suggestions and narrative selection, while unanalyzed selected videos are handled automatically during generation.
- Parse the user's natural-language request with the configured text model and show an inline structured confirmation card before generation; never silently apply inferred fields.
- Keep Agent feedback append-only for the active run and stream safe stage, progress, candidate, deduplication, validation, and draft events without exposing private chain-of-thought.
- After a cut is generated, reuse the fixed conversation composer for natural-language revisions; apply trusted local clip edits directly and confirm structural replans inline before replacing the current cut.
- Treat an alternative narrative as meaningfully different only when its selected passage set changes; when enough unused candidates exist, keep overlap with the previous plan at or below 50%, otherwise disclose the reuse ratio.
