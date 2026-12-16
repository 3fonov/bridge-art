"""Connected string-art search using coarse-to-fine opaque-filament coverage.

Original implementation. Image coordinates use positive Y down. No printer moves
are generated here; the edges are the ordered visual chords only.
"""

from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageFilter


def _resize(values: np.ndarray, size: int) -> np.ndarray:
    if values.shape == (size, size):
        return values.astype(np.float32, copy=True)
    image = Image.fromarray(values.astype(np.float32), mode="F")
    return np.asarray(image.resize((size, size), Image.Resampling.BOX), dtype=np.float32)


def _bank(pin: int, pins: np.ndarray, size: int):
    """Padded nearest-pixel chord samples plus physical fractional coverage."""
    coords = np.rint((pins + 1.0) * (size - 1) / 2.0).astype(np.int32)
    start = coords[pin]
    delta = coords - start
    count = np.max(np.abs(delta), axis=1) + 1
    width = int(count.max())
    t = np.arange(width, dtype=np.float32)[None, :] / np.maximum(count[:, None] - 1, 1)
    t = np.minimum(t, 1)
    xy = np.rint(start[None, None, :] + delta[:, None, :] * t[:, :, None]).astype(np.int32)
    indices = xy[:, :, 1] * size + xy[:, :, 0]
    valid = np.arange(width)[None, :] < count[:, None]
    # The solver matches an opaque 0.30 mm strand in a 140 mm aperture. A
    # diagonal pixel has more covered area than an axis-aligned raster sample.
    length = np.sqrt(np.sum(delta.astype(np.float32) ** 2, axis=1))
    pixel_width = 0.30 / 140.0 * (size - 1)
    coverage = np.clip(pixel_width * length / np.maximum(count, 1), 0.001, 0.95)
    return indices, valid, count.astype(np.float32), coverage.astype(np.float32)


def solve(target: np.ndarray, pin_count: int = 240, line_count: int = 1200, seed: int = 0) -> dict:
    """Approximate a grayscale target with a connected sequence of circular chords.

    This is a multi-resolution projected-area model, not a sag or crossing-height
    simulation. Composite darkness saturates under overlapping opaque strands,
    unlike a conventional unlimited additive residual solver.
    """
    image = np.asarray(target, dtype=np.float32)
    if image.ndim != 2 or image.shape[0] != image.shape[1] or image.shape[0] < 32:
        raise ValueError("target must be a square grayscale array at least 32 pixels wide")
    if not np.all(np.isfinite(image)) or image.min() < 0 or image.max() > 1:
        raise ValueError("target must contain finite values in [0, 1]")
    if pin_count < 32 or line_count < 1:
        raise ValueError("At least 32 pins and one line are required")
    # No random draws are needed: seed is accepted for the common agent API.
    del seed
    angles = np.arange(pin_count, dtype=np.float64) * (2 * math.pi / pin_count) - math.pi / 2
    pins = np.column_stack((np.cos(angles), np.sin(angles)))
    sizes = list(dict.fromkeys((image.shape[0], max(24, image.shape[0] // 2), max(16, image.shape[0] // 4))))
    targets, canvases, caches, loss_weights = [], [], [], []
    for size in sizes:
        darkness = 1 - _resize(image, size)
        yy, xx = np.mgrid[:size, :size]
        disc = (2 * xx / (size - 1) - 1) ** 2 + (2 * yy / (size - 1) - 1) ** 2 <= 1.01
        # Local contrast is strengthened only within the central face, where
        # recognizable eyes, nose and mouth matter more than stone texture.
        xf, yf = 2 * xx / (size - 1) - 1, 2 * yy / (size - 1) - 1
        face = np.exp(-((xf / 0.62) ** 2 + ((yf - 0.30) / 0.65) ** 2))
        smooth = np.asarray(Image.fromarray(np.uint8(darkness * 255)).filter(
            ImageFilter.GaussianBlur(max(0.7, size / 80))), dtype=np.float32) / 255
        darkness = np.clip(darkness + 0.55 * face * (darkness - smooth), 0, 1)
        targets.append((darkness * disc).ravel())
        loss_weights.append((1 + 4 * face).astype(np.float32).ravel())
        canvases.append(np.zeros(size * size, dtype=np.float32))
        caches.append({})

    def get_bank(level: int, pin: int):
        if pin not in caches[level]:
            caches[level][pin] = _bank(pin, pins, sizes[level])
        return caches[level][pin]

    used = np.zeros((pin_count, pin_count), dtype=np.uint8)
    edge_list = []
    # Choose the first pin by a coarse global scan, avoiding an arbitrary blank
    # corner start. This is a rendering decision, not a nozzle priming move.
    initial_scores = []
    for pin in range(pin_count):
        idx, mask, count, coverage = get_bank(len(sizes) - 1, pin)
        delta = np.abs(np.arange(pin_count) - pin)
        gap = np.minimum(delta, pin_count - delta)
        values = (targets[-1][idx] * mask).sum(axis=1) / count
        values[gap < max(12, pin_count // 20)] = -np.inf
        initial_scores.append(float(values.max()))
    current = int(np.argmax(initial_scores))
    min_gap = max(12, pin_count // 20)
    objective_history = []
    restarts = 0

    def score_from(pin, weights):
        scores = np.zeros(pin_count, dtype=np.float32)
        banks = []
        for level in range(len(sizes)):
            bank = get_bank(level, pin)
            banks.append(bank)
            idx, mask, count, coverage = bank
            canvas = canvases[level][idx]
            effect = (1 - canvas) * coverage[:, None]
            residual = targets[level][idx] - canvas
            gain = ((2 * residual * effect - effect * effect) * mask * loss_weights[level][idx]).sum(axis=1)
            scores += weights[level] * gain / (count * coverage) * np.sqrt(count / (sizes[level] - 1))
        distance = np.abs(np.arange(pin_count) - pin)
        allowed = np.minimum(distance, pin_count - distance) >= min_gap
        allowed &= used[pin] == 0
        scores[~allowed] = -np.inf
        return scores, banks

    for step in range(line_count):
        progress = step / max(1, line_count - 1)
        # Begin with the global head silhouette and mass; progressively increase
        # the influence of facial details without discarding the broad tones.
        weights = np.array([0.02 + 0.08 * progress, 0.18 + 0.22 * progress, 0.80 - 0.30 * progress], dtype=np.float32)
        weights = weights[:len(sizes)]
        weights /= weights.sum()
        scores, banks = score_from(current, weights)
        next_pin = int(np.argmax(scores))
        if scores[next_pin] <= 0:
            # A local walk can strand the solver at a pale perimeter anchor.
            # Search other anchors before declaring the remaining portrait done.
            best = None
            for pin in range(pin_count):
                choices, candidate_banks = score_from(pin, weights)
                candidate = int(np.argmax(choices))
                gain = float(choices[candidate])
                if gain > 0 and (best is None or gain > best[0]):
                    best = gain, pin, candidate, choices, candidate_banks
            if best is None:
                break
            _, current, next_pin, scores, banks = best
            restarts += 1
        objective_history.append(float(scores[next_pin]))
        for level, bank in enumerate(banks):
            idx, mask, _, coverage = bank
            pixels = idx[next_pin, mask[next_pin]]
            # Raster samples have unique major-axis pixels, so assignment is
            # safe without repeated-index accumulation.
            canvases[level][pixels] += (1 - canvases[level][pixels]) * coverage[next_pin]
        edge_list.append([current, next_pin])
        used[current, next_pin] = used[next_pin, current] = 1
        current = next_pin

    errors = [float(np.mean((canvas - wanted) ** 2)) for canvas, wanted in zip(canvases, targets)]
    return {
        "pins": pins.tolist(),
        "edges": edge_list,
        "metrics": {
            "algorithm": "multiscale opaque coverage, local-contrast coarse-to-fine search with anchor restarts",
            "assumed_strand_diameter_mm": 0.30,
            "assumed_aperture_mm": 140.0,
            "resolutions": sizes,
            "mse_by_resolution": errors,
            "connected_path": restarts == 0,
            "restarts": restarts,
            "stopping_rule": "stop when no unused chord improves the multiscale weighted objective",
            "minimum_pin_gap": min_gap,
            "duplicate_edges": 0,
            "last_marginal_gain": objective_history[-1] if objective_history else None,
            "physical_limit": "No sag, joint buildup, nozzle clearance or attachment simulation",
        },
    }
