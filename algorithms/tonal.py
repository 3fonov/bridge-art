"""Connected greedy tonal string art with an opaque, subpixel strand model.

This module owns only the image-to-chord decision.  It does not construct printer
commands or claim to predict airborne filament sag.
"""

from __future__ import annotations

import math
import time

import numpy as np


def solve(target: np.ndarray, pin_count=240, line_count=1200, seed=0) -> dict:
    """Approximate a white-background grayscale image with circular-rim chords.

    ``line_count`` is an upper bound: adding a chord stops when no unused chord
    improves the estimated perceptual tonal score. Pins use image coordinates (positive Y down).
    The model assumes a 140 mm opening and a 0.30 mm opaque filament; pixel
    coverage approximates its width rather than making individual strings
    artificially translucent.  Preview at physical width remains essential.
    """
    started = time.monotonic()
    target = np.asarray(target, dtype=np.float32)
    if target.ndim != 2 or target.shape[0] != target.shape[1]:
        raise ValueError("target must be a square grayscale array")
    if target.shape[0] < 16 or not np.isfinite(target).all():
        raise ValueError("target must be finite and at least 16×16")
    if not (0 <= target.min() <= target.max() <= 1):
        raise ValueError("target grayscale must be within [0, 1]")
    if pin_count < 32 or line_count < 1:
        raise ValueError("at least 32 pins and one requested line are required")

    size = target.shape[0]
    angles = np.arange(pin_count, dtype=np.float64) * (2 * math.pi / pin_count)
    pins = np.column_stack((np.cos(angles), np.sin(angles)))
    xy = (pins + 1) * ((size-1)/2)
    center = (size-1)/2
    yy, xx = np.mgrid[:size, :size]
    disk = ((xx-center)**2+(yy-center)**2 <= center**2).ravel()
    desired = target.ravel().copy()
    desired[~disk] = 1
    # Upright portrait attention: prioritise the interior face over the white
    # surround, hair texture and very dark neck/chin silhouette.  Penalising all
    # white background pixels equally otherwise spends the chord budget on tall
    # side streaks and a black lower boundary instead of eyes, nose and mouth.
    nx, ny = xx/(size-1), yy/(size-1)
    attention = (0.12 + 2.0*np.exp(-((nx-0.5)/0.32)**4-((ny-0.58)/0.34)**4)).ravel().astype(np.float32)
    attention[~disk] = 0.12
    canvas = np.ones(size*size, dtype=np.float32)
    width_pixels = 0.30 / 140.0 * (size-1)
    cache: dict[int, tuple] = {}
    used = np.zeros((pin_count, pin_count), dtype=bool)
    min_gap = min(12, pin_count//4)
    sigma = 2.0
    radius = 6
    kernel = np.exp(-np.arange(-radius, radius+1, dtype=np.float32)**2/(2*sigma*sigma))
    kernel /= kernel.sum()

    def blur(values):
        image = values.reshape(size, size)
        padded = np.pad(image, ((0,0),(radius,radius)), mode="edge")
        horizontal = sum(float(weight)*padded[:,i:i+size] for i,weight in enumerate(kernel))
        padded = np.pad(horizontal, ((radius,radius),(0,0)), mode="edge")
        return sum(float(weight)*padded[i:i+size,:] for i,weight in enumerate(kernel)).ravel()

    desired_blur = blur(desired)
    gradient = canvas-desired

    def candidates(start):
        """Each row samples one candidate chord; zero weights pad short rows."""
        if start in cache:
            return cache[start]
        indices = np.zeros((pin_count, size+2), dtype=np.int32)
        coverage = np.zeros((pin_count, size+2), dtype=np.float32)
        valid = np.zeros(pin_count, dtype=bool)
        lengths = np.ones(pin_count, dtype=np.float32)
        for end in range(pin_count):
            gap = min((end-start) % pin_count, (start-end) % pin_count)
            if gap < min_gap:
                continue
            a, b = xy[start], xy[end]
            length = float(np.linalg.norm(b-a))
            count = int(math.ceil(float(np.max(np.abs(b-a)))))+1
            samples = np.rint(np.linspace(a, b, count)).astype(np.int32)
            samples = np.clip(samples, 0, size-1)
            pixels, repeats = np.unique(samples[:, 1]*size+samples[:, 0], return_counts=True)
            # Coverage is opaque strand area divided by pixel area.  This is an
            # antialias approximation, not an adjustable visual line opacity.
            weights = np.minimum(0.98, repeats * width_pixels * length / count)
            indices[end, :len(pixels)] = pixels
            coverage[end, :len(pixels)] = weights
            lengths[end] = length
            valid[end] = True
        cache[start] = indices, coverage, valid, lengths
        return cache[start]

    def best_from(start):
        indices, coverage, valid, lengths = candidates(start)
        before = canvas[indices]
        change = before*coverage
        # Match the perceived tone after optical averaging, rather than trying
        # to match an opaque subpixel line to one isolated grayscale pixel.
        # The response-energy term approximates a blurred thin line's norm.
        improvement = np.sum(2*gradient[indices]*change-0.14*change*change*attention[indices], axis=1)
        # A mild cost normalization balances fidelity with chord print length.
        scores = improvement / np.sqrt(lengths)
        scores[~valid | used[start]] = -np.inf
        end = int(np.argmax(scores))
        return end, float(scores[end]), indices[end], coverage[end]

    edges = []
    current = int(seed) % pin_count
    restarts = 0
    total_length_pixels = 0.0
    for _ in range(line_count):
        gradient = blur((blur(canvas)-desired_blur)*attention)
        end, gain, indices, coverage = best_from(current)
        if gain <= 1e-8:
            # A connected walk may finish before disconnected tonal regions do.
            # Restart only if another anchor still has a useful unused chord.
            alternative = None
            for start in range(pin_count):
                choice = best_from(start)
                if choice[1] > 1e-8 and (alternative is None or choice[1] > alternative[1][1]):
                    alternative = start, choice
            if alternative is None:
                break
            current, (end, gain, indices, coverage) = alternative
            restarts += 1
        positive = coverage > 0
        indices, coverage = indices[positive], coverage[positive]
        canvas[indices] *= 1-coverage
        total_length_pixels += float(np.linalg.norm(xy[end]-xy[current]))
        used[current, end] = used[end, current] = True
        edges.append([int(current), end])
        current = end

    return {
        "pins": pins.tolist(),
        "edges": edges,
        "metrics": {
            "algorithm": "perceptual connected greedy tonal residual",
            "coverage_model": "opaque 0.30 mm strand, subpixel area approximation on Ø140 mm opening",
            "requested_line_limit": int(line_count),
            "line_count": len(edges),
            "restarts": restarts,
            "min_pin_separation": min_gap,
            "portrait_attention": "soft upright facial-interior weighting; suppresses neck and silhouette dominance",
            "perceptual_sigma_pixels": sigma,
            "target_rmse_from_white": float(np.sqrt(np.mean((1-desired[disk])**2))),
            "model_rmse": float(np.sqrt(np.mean((canvas[disk]-desired[disk])**2))),
            "model_perceptual_rmse": float(np.sqrt(np.mean((blur(canvas)[disk]-desired_blur[disk])**2))),
            "total_bridge_length_mm": total_length_pixels * 140/(size-1),
            "bridge_motion_seconds_at_25_mm_s": total_length_pixels * 140/(size-1) / 25,
            "elapsed_seconds": round(time.monotonic()-started, 3),
            "physical_validation": "unprinted; geometry model does not predict sag or welded crossing buildup",
        },
    }
