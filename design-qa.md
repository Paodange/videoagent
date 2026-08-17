# Agent 对话创作 Design QA

## Evidence

- Source visual truth: `C:\Project\SuperAgent\ui\SuperAgent.Desktop\WebApp\qa\p04-agent-page.png`
- Implementation screenshot: `C:\Project\SuperAgent\ui\SuperAgent.Desktop\WebApp\qa\agent-interaction-final.png`
- Combined comparison: `C:\Project\SuperAgent\ui\SuperAgent.Desktop\WebApp\qa\agent-interaction-comparison.png`
- Source pixels: 1440 × 1024 at 1×.
- Implementation pixels and CSS viewport: 1280 × 720 at 1×.
- State: light theme; AI creation initial state; model not configured; no active Agent run.
- Normalization: both images were normalized to 720px height in the combined comparison. The implementation was also inspected at its native 1280 × 720 product minimum viewport.

## Findings

No actionable P0, P1, or P2 differences remain.

- Fonts and typography: the existing system font stack, weights, hierarchy, wrapping, truncation, and compact desktop density remain consistent with the approved shell.
- Spacing and layout rhythm: navigation, title bar, message region, execution card, and composer preserve the established grid. The document remains exactly one viewport high (`scrollHeight = innerHeight = 720`); the message region scrolls independently and the primary action remains visible when creation settings expand.
- Colors and visual tokens: the established SuperAgent blue, neutral borders, muted copy, success green, warning amber, and failure red remain mapped to semantic states with readable contrast.
- Image quality and assets: the existing SuperAgent logo and Phosphor icon library are retained; no placeholder imagery, emoji, handcrafted SVG, or CSS-drawn replacement was introduced.
- Copy and content: labels distinguish requirement understanding, material analysis, narrative planning, complete-sentence selection, preview creation, and post-generation revision. Safe event copy reports execution evidence without exposing private model reasoning.

## Primary Interactions Tested

- Open the AI creation page at 1280 × 720.
- Expand creation settings and verify the fixed `生成视频` action remains visible.
- Verify the document does not gain a body-level scrollbar when settings expand.
- Verify the requirement composer, material picker, smart completion state, model settings entry, and material library entry are present and reachable.
- Verify the browser console contains no warnings or errors.
- Verify requirement confirmation, Agent event rendering, natural-language revision payload redaction, and fixed composer state through the Web unit suite.

## Comparison History

1. The approved source used `素材工作区`; the implementation intentionally uses `素材库` after the separately approved persistent-library redesign. This is an accepted information-architecture change, not visual drift.
2. The implementation adds a compact `根据设置生成描述` affordance and explicit `理解需求` stage. Both reuse existing button and progress-row anatomy and do not displace the fixed primary action.

No P0/P1/P2 visual fix iteration was required in this pass.

## Focused Region Comparison

A separate focused crop was not required because the complete composer, progress labels, button states, typography, and spacing are readable at the native 1280 × 720 capture. Structured requirement and revision-confirmation state behavior is covered by component/unit tests; it does not alter the established card or modal visual language.

## Implementation Checklist

- [x] Structured natural-language requirement confirmation before generation.
- [x] Append-only safe Agent events for material analysis, narrative planning, selection, and draft creation.
- [x] Fixed composer and primary action with independently scrolling conversation content.
- [x] Natural-language local edit and confirmed structural replan after generation.
- [x] Alternative-plan overlap disclosure and candidate diversity validation.
- [x] Browser build, unit, Sites-worker, Python, and WPF host regression suites.

## Follow-up Polish

- P3: add an explicit non-production visual fixture for requirement-confirmation and post-generation revision cards if those states need future screenshot-based pixel regression.

final result: passed
