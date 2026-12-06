"""Fax and scan degradation with Augraphy, one seeded pipeline per page.

Each profile combines Augraphy phases (ink, paper, post) with a final skew we
control ourselves, so the skew range is explicit and the same for every page
of a profile. Fax profiles end bilevel (the TIFF writer thresholds them); the
scan profile stays grayscale.

Augraphy is part of the ``render`` extra and runs in the generator image.
"""

from __future__ import annotations

import random
from typing import Any

import numpy as np
from PIL import Image

from faxfhir_evals.render.specs import Profile

SKEW_DEGREES: dict[Profile, float] = {
    Profile.SCAN: 0.8,
    Profile.FAX_FINE: 1.2,
    Profile.FAX_STANDARD: 1.5,
    Profile.FAX_HEAVY: 2.5,
}
"""Largest absolute skew per profile; the prepare stage deskews up to 5 degrees."""


def _faxify(ag: Any) -> Any:
    """Fax machines threshold text (Otsu adapts to light pages); halftoning is for photos."""
    return ag.Faxify(monochrome=1, monochrome_method="threshold_otsu", halftone=0, p=1)


def _phases(profile: Profile) -> tuple[list[Any], list[Any], list[Any]]:
    import augraphy as ag

    if profile is Profile.SCAN:
        return (
            [ag.InkBleed(intensity_range=(0.1, 0.3), p=0.5)],
            [ag.NoiseTexturize(sigma_range=(2, 4), turbulence_range=(2, 4), p=0.6)],
            [ag.SubtleNoise(p=0.6), ag.Jpeg(quality_range=(60, 90), p=0.7)],
        )
    if profile is Profile.FAX_HEAVY:
        return (
            [
                ag.InkBleed(intensity_range=(0.4, 0.7), p=1),
                ag.LowInkRandomLines(count_range=(8, 20), use_consistent_lines=False, p=1),
            ],
            [ag.NoiseTexturize(sigma_range=(4, 8), turbulence_range=(3, 6), p=1)],
            [ag.DirtyDrum(line_width_range=(1, 3), p=0.5), _faxify(ag)],
        )
    # Fine and standard: an ordinary fax. No drum streaks; those belong to the heavy profile.
    return (
        [
            ag.InkBleed(intensity_range=(0.1, 0.3), p=0.5),
            ag.LowInkRandomLines(count_range=(2, 6), use_consistent_lines=False, p=0.4),
        ],
        [ag.NoiseTexturize(sigma_range=(2, 4), turbulence_range=(2, 4), p=0.5)],
        [_faxify(ag)],
    )


def degrade_page(image: Image.Image, profile: Profile, seed: int) -> Image.Image:
    """Degrade one 8-bit grayscale page. Same inputs give the same output."""
    if profile is Profile.NONE:
        return image
    import augraphy as ag

    ink, paper, post = _phases(profile)
    random.seed(seed)
    np.random.seed(seed % 2**32)
    pipeline = ag.AugraphyPipeline(
        ink_phase=ink, paper_phase=paper, post_phase=post, random_seed=seed
    )
    array = np.asarray(image.convert("L"))
    result = pipeline(array)
    degraded = Image.fromarray(_to_gray(result))
    angle = random.Random(seed).uniform(-SKEW_DEGREES[profile], SKEW_DEGREES[profile])
    return degraded.rotate(angle, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=255)


def _to_gray(array: Any) -> np.ndarray[Any, np.dtype[np.uint8]]:
    """Augraphy may return BGR, BGRA or float arrays; normalise to uint8 grayscale."""
    result = np.asarray(array)
    if result.ndim == 3:
        result = result[..., :3].mean(axis=2)
    if result.dtype != np.uint8:
        result = np.clip(result, 0, 255).astype(np.uint8)
    return result
