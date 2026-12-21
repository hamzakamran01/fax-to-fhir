# ADR 0030: Phone captures on photographed paper

- Status: accepted
- Date: 2026-12-21
- Deciders: Hamza Kamran

## Context

40 documents of the dataset (`real_world_capture`) were planned as printed pages photographed with a phone. That needs a printer, a phone and an afternoon of a person's time, nobody else can repeat it, and every photo would have to be checked for private things in the background. A purely computed fold or shadow would test our own drawing code instead of paper.

## Decision

Print the pages onto photographs of real paper from the [UVDoc dataset](https://github.com/tanguymagne/UVDoc-Dataset) (ETH Zurich, MIT licence, Copyright (c) 2023 Tanguy Magne).

- UVDoc holds photos of blank A4 sheets that were folded, curled, crumpled or tilted, each with a measured grid that says where every point of the flat sheet is in the photo. We bend our page along that grid and multiply it with the light of the photo.
- 60 sheets are pinned by byte range and SHA-256: 77 MB of a 24.5 GB archive. Nothing of them is committed. One sheet is used per page and none twice.
- Two profiles, 20 documents each: `photo` (the whole photo with the table around the sheet) and `photo_scan` (what a scanning app makes of it: straightened by the four corners, light evened out, folds still there).
- The background pictures in UVDoc come from a dataset for research use only. We do not use them. The cloth in the original photos, in grayscale, is the table.
- Split, case and form of every document are the ones planned before. The manifest `source` is `uvdoc_sheet`.

## Consequences

- All 340 documents now exist and are built by one command. A full rebuild left the other 300 byte-identical and the splits unchanged, and two separate renders of the 40 captures match.
- The step that waited for the owner is gone, with the owner kit and the `attach` command.
- What is real: the shape of the paper, the folds and the light. What we add: the print, some blur, sensor noise and JPEG. Photos are 1080 pixels wide and are enlarged about two times. Hands, clips, stains and strong perspective are not covered.
- h5py joins the generator to read the grids. The worker and the api do not get it.

## First result

Rules baseline with Tesseract on development documents, no model:

| Kind                        | Documents | Critical fields correct | Silent critical errors |
| --------------------------- | --------- | ----------------------- | ---------------------- |
| Typed PDF (`clean`)         | 47        | 98.2%                   | 0                      |
| Phone capture, scanning app | 14        | 72.6%                   | 0                      |
| Phone capture, plain photo  | 10        | 60.0%                   | 0                      |

## Alternatives considered

- **Print and photograph**: the most real, but not repeatable and it waits for a person.
- **Augraphy folds and shadows**: already in the dataset's tools, but the paper is computed.
