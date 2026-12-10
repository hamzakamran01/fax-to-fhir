# Design system

The review app (`apps/web`) is a tool for long sessions of careful work: a coordinator reads a fax, checks each value against its evidence, and approves a write to the EHR. The design system serves that job. It favors calm surfaces, dense but legible data, keyboard speed and status that never depends on color alone.

The living reference is the **`/design` page** of the app: every token and component on one screen, switchable between light, dark, comfortable and compact. It holds no data and needs no sign-in.

## Principles

1. **Evidence first.** A value is never shown without a way to see where it came from (page, box, confidence).
2. **One primary action per view.** Primary buttons are for the decision the screen exists for: approve, approve text, record request. Destructive actions are red and always confirm.
3. **Status is color plus icon plus word.** Badges, callouts and meters pair a tone with an icon and text, so they work for color-blind users and in grayscale print.
4. **Calm by default, loud only for risk.** Neutral surfaces; warning and danger are reserved for things a person must act on (overdue, failed, unknown delivery).
5. **Keyboard first.** Every flow works without a mouse. `Ctrl K` opens the command palette anywhere; `?` lists the shortcuts of the current screen.
6. **Never imply real data.** The synthetic-data notice is always visible, and examples use invented values only.

## Tokens

All tokens live in `apps/web/src/app/globals.css` as CSS custom properties in OKLCH, each with a light and a dark value through `light-dark()`. Tailwind 4 exposes them as utilities through `@theme inline` (`bg-surface`, `text-muted-foreground`, `bg-chart-2`). Components use semantic tokens only, never palette colors, so a theme is a token swap.

| Group    | Tokens                                                                                    | Use                                                             |
| -------- | ----------------------------------------------------------------------------------------- | --------------------------------------------------------------- |
| Surfaces | `background`, `surface`, `surface-muted`, `surface-sunken`, `nav`                         | Page, cards, hover and wells, inputs and tracks, the dark rail  |
| Text     | `foreground`, `muted-foreground`, `subtle-foreground`                                     | Body, secondary lines, captions and hints                       |
| Lines    | `border`, `border-strong`, `ring`                                                         | Dividers, control outlines, focus                               |
| Tones    | `primary`, `info`, `success`, `warning`, `danger`, each with `-subtle` and `-foreground`  | Solid fills, tinted backgrounds, text on tinted backgrounds     |
| Evidence | `evidence`, `evidence-flag`, `evidence-active`                                            | Boxes drawn over the fax image                                  |
| Charts   | `chart-1` to `chart-5`, `chart-grid`                                                      | Ordered categorical series; a series keeps its color everywhere |
| Motion   | `duration-fast` (120 ms), `duration-base` (180 ms), `duration-slow` (280 ms), two easings | Hover, enter, progress; removed under `prefers-reduced-motion`  |
| Layering | `z-sticky`, `z-nav`, `z-overlay`, `z-modal`, `z-toast`                                    | Stacking without magic numbers                                  |
| Density  | `row-height`, `control-height`                                                            | Read by tables and controls; switched by `data-density`         |
| Shape    | `radius` and `radius-sm` to `radius-xl`, `shadow-sm` to `shadow-lg`                       | Corners and elevation                                           |

Every text and background pair meets WCAG 2.1 AA (4.5:1 for text, 3:1 for control boundaries) in both themes. Check a new pair before adding it.

## Preferences

Theme (`system`, `light`, `dark`) and density (`comfortable`, `compact`) are stored in cookies (`faxfhir_theme`, `faxfhir_density`), so the server renders the right attributes on the first paint and nothing flashes. They are set from the account menu, the command palette or the `/design` page through `applyPreference` in `src/lib/ui/theme.ts`. Data tables opt in to density with the `density-rows` class.

## Components

Primitives live in `apps/web/src/components/ui`; product components compose them.

| Component                                                                                 | Notes                                                                                                                                                                       |
| ----------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Button`                                                                                  | Variants primary, outline, secondary, subtle, ghost, danger, danger-outline, link; sizes xs to lg; `loading` disables it and sets `aria-busy`. Defaults to `type="button"`. |
| `Badge`                                                                                   | Tones neutral, primary, info, success, warning, danger, outline, solidDanger; optional status `dot`.                                                                        |
| `StateBadge`, `PriorityBadge`, `SlaBadge`                                                 | The document lifecycle, priority and SLA, each with a fixed icon and word.                                                                                                  |
| `Callout`                                                                                 | Inline message with title and actions; danger uses `role="alert"`, the rest `role="note"`.                                                                                  |
| `EmptyState`                                                                              | What the list is, why it is empty, what to do next.                                                                                                                         |
| `Spinner`, `LoadingState`, `Skeleton`, `ShellSkeleton`                                    | Fetching inside a panel, and route-level skeletons that keep the frame still.                                                                                               |
| `Progress`, `ConfidenceMeter`                                                             | Determinate progress, and extraction confidence with its number.                                                                                                            |
| `Input`, `Textarea`, `NativeSelect`, `Label`, `Field`                                     | `Field` wires the label, hint and error to the control (`aria-describedby`, `aria-invalid`).                                                                                |
| `SegmentedControl`                                                                        | A radio group with arrow-key navigation.                                                                                                                                    |
| `Card` and its parts, `SectionHeader`, `Separator`                                        | Grouping and naming content; the section header holds the section's action.                                                                                                 |
| `Stat`                                                                                    | A key figure with a delta that knows whether up is good.                                                                                                                    |
| `DescriptionList`                                                                         | Term, value and a trailing cell (confidence, evidence jump); empty values read "Not read".                                                                                  |
| `Avatar`, `Kbd`, `Breadcrumbs`, `Tooltip`, `Dialog`, `DropdownMenu`, `Tabs`, `RadioCards` | Supporting pieces; Radix provides the interaction and focus handling of the overlays.                                                                                       |
| `Logo`, `LogoMark`                                                                        | The mark: a fax page resolving into a structured record.                                                                                                                    |

## Shell

- **Navigation rail**: sections from one model (`src/lib/ui/nav.ts`) filtered by permission, with live counts (waiting documents, failed writes) and the EHR write switch state.
- **Top bar**: breadcrumbs and the search trigger.
- **Command palette** (`Ctrl K`): go to a section, apply a queue shortcut (overdue, needs attention, mine), open a pasted document id, switch theme or density. It follows the ARIA combobox and listbox pattern.
- **Status pages**: branded not-found and error pages; the error page shows only an opaque reference.

## Writing

Plain, specific and calm. Say what happened and what to do next ("The EHR refused the bundle. Retrying is safe."). Name the thing, not the system ("Approve text", not "Submit"). No em dashes, no "HIPAA compliant" (say "HIPAA-aware architecture on synthetic data"), no exclamation marks.

## Adding to the system

1. Prefer an existing primitive or a variant of one.
2. Use semantic tokens; add a token only with a light and a dark value and a contrast check.
3. Give it a test when it has behavior (keyboard, ARIA wiring, loading), and show it on `/design`.
