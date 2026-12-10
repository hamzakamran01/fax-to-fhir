# ADR 0023: Design system v2, built on the existing tokens

- Status: accepted
- Date: 2026-12-10
- Deciders: Hamza Kamran

## Context

The review app had a sound token base (OKLCH semantic tokens, light and dark through `light-dark()`, shadcn-style primitives on Radix) but each panel solved loading, empty, error and status messages its own way, buttons rebuilt their busy state by hand, there was no way to move between screens by keyboard, and the system was documented nowhere. Later features (prior auth, patient confirmation) multiplied the one-off patterns.

## Decision

- **Extend, do not replace.** Keep Tailwind 4, Radix, Geist and the token names; add tokens instead of a new library: an `info` tone, an ordered chart palette, motion durations and easings, a layering scale and density variables.
- **A density preference** (`comfortable`, `compact`) next to the theme, stored in a cookie so the server renders it on the first paint. Tables opt in with one class.
- **Primitives for every recurring pattern**: `Callout`, `EmptyState`, `Spinner` and `LoadingState`, `Progress`, `Stat`, `DescriptionList`, `SectionHeader`, `Separator`, `Avatar`, `Breadcrumbs`, `SegmentedControl`, `Textarea` and an accessible `Field`; `Button` gains `loading`, `xs` and `danger-outline`; `Badge` gains `info` and a status dot. Panels and pages move onto them.
- **One navigation model** (`src/lib/ui/nav.ts`) feeds the rail, the breadcrumbs and a **command palette** (`Ctrl K`) built on the Radix dialog with the ARIA combobox pattern. No new dependency.
- **Route skeletons** inside a static copy of the shell, and branded not-found and error pages.
- **A living reference at `/design`** (public, static, no data) and `docs/DESIGN_SYSTEM.md`.

## Alternatives considered

- **A component library swap (MUI, Mantine, Chakra)**: large dependency and visual reset for no gain in accessibility; the Radix base already handles focus and overlays.
- **cmdk for the palette**: a good library, but the palette needs one list with groups and a pasted-id shortcut; about 250 lines on the existing dialog cover it without a dependency.
- **Storybook for the reference**: heavier tooling and a second build; a page inside the app is always in sync and doubles as a visual check.

## Consequences

- New UI should compose these primitives; one-off status markup is a review comment.
- Behavior-bearing primitives carry tests (loading, field wiring, alert roles, keyboard), and the palette has its own tests.
- The command palette is the main keyboard entry point; screen-level shortcuts (`j`, `k`, `a`, `x`, `?`) stay as they were and ignore modified keys, so they do not clash.
