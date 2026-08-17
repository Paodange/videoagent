# 素材库与素材篮 Design QA

## Evidence

- Source visual truth: `C:\Project\SuperAgent\ui\SuperAgent.Desktop\WebApp\qa\p04-material-workspace.png`
- Approved interaction direction: persistent source-folder library, missing-file recovery, and a per-creation material basket.
- Implementation screenshot: `C:\Project\SuperAgent\ui\SuperAgent.Desktop\WebApp\qa\material-library-final.png`
- Focused picker screenshot: `C:\Project\SuperAgent\ui\SuperAgent.Desktop\WebApp\qa\material-picker-final.png`
- Combined comparison: `C:\Project\SuperAgent\ui\SuperAgent.Desktop\WebApp\qa\material-library-comparison.png`
- Source pixels: 1440 × 1024 at 1×.
- Implementation pixels and CSS viewport: 1280 × 720 at 1×.
- State: light theme; persistent library loaded; available folder selected; analyzed videos visible; creation basket drawer tested separately.
- Normalization: the combined comparison keeps both captures at native scale because the source is the prior product shell and visual-language reference, while the approved information architecture intentionally adds a third folder column.

## Findings

No actionable P0, P1, or P2 differences remain.

- Fonts and typography: the existing system font stack, hierarchy, weights, truncation, and compact desktop density remain consistent with the source shell.
- Spacing and layout rhythm: sidebar, header, tab bar, list rows, detail panel, and fixed bottom action preserve the established grid and spacing language. Each content region scrolls independently.
- Colors and visual tokens: the existing SuperAgent blue, neutral borders, green success state, amber changed state, and red missing/error state are used consistently and retain readable contrast.
- Image quality and assets: the existing logo and Phosphor icon set are retained. Browser preview intentionally shows a native-file notice; WPF renders the real local video player.
- Copy and content: labels clearly distinguish persistent `素材库`, current creation folder, file availability, analysis state, and `本次创作素材`.

## Primary Interactions Tested

- Open the material picker from AI creation.
- Switch source folders in the picker.
- Select all available videos and confirm the basket.
- Open the material library.
- Switch between available source folders.
- Open a missing source folder and verify the relink action.
- Verify the primary generation and return-to-creation controls remain fixed and visible.
- Vite production build completed without compilation errors; browser DOM interactions completed without an error overlay or unhandled task failure.

## Comparison History

1. P2: the center video table produced a horizontal scrollbar at the 1280 × 720 QA viewport.
   - Fix: reduced thumbnail, padding, gap, duration, and status columns while preserving truncation.
   - Post-fix evidence: `material-library-final.png` has no horizontal scrollbar and keeps the detail panel visible.
2. P2: the disabled material-picker confirmation button wrapped and clipped `使用这 0 个素材`.
   - Fix: assigned the primary picker action a 164px minimum width and no-wrap behavior.
   - Post-fix evidence: `material-picker-final.png` shows the complete label.

## Focused Region Comparison

The picker was captured separately because checkbox states, changed-file disabling, folder switching, and the confirmation action are not readable in the full material-library comparison.

## Implementation Checklist

- [x] Persistent folder navigation.
- [x] Available, changed, missing, pending, completed, and failed states.
- [x] Missing-folder relink affordance.
- [x] Creation material basket with per-video selection.
- [x] Fixed primary actions and independent scrolling regions.
- [x] Responsive desktop grid at the product minimum window size.

## Follow-up Polish

- P3: add generated video thumbnails after the backend exposes a stable thumbnail cache.

final result: passed
