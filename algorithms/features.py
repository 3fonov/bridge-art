"""Feature-weighted circular-chord portrait approximation.

Pins use normalized image coordinates: positive Y downward. Selection operates
on coarse, area-averaged opaque-strand coverage so that halftoned middle grays
are meaningful; exported strands themselves are opaque and 0.30 mm wide.
"""

import math

import numpy as np
from PIL import Image, ImageFilter


def solve(target, pin_count=240, line_count=1200, seed=0, density_scale=1.0):
    target = np.asarray(target, dtype=np.float32)
    if target.ndim != 2 or target.shape[0] != target.shape[1]:
        raise ValueError("features.solve expects a square grayscale image")
    if not np.isfinite(target).all() or target.min() < 0 or target.max() > 1:
        raise ValueError("target must be finite grayscale in [0, 1]")
    if pin_count < 32 or line_count < 1:
        raise ValueError("Need at least 32 pins and one line")
    if not math.isfinite(density_scale) or not 0.1 <= density_scale <= 1.5:
        raise ValueError("Density scale must be 0.1–1.5")

    size = min(72, target.shape[0])
    image = Image.fromarray(np.uint8(target * 255)).resize((size, size), Image.Resampling.LANCZOS)
    smooth = np.asarray(image.filter(ImageFilter.GaussianBlur(0.55)), dtype=np.float32) / 255
    gy, gx = np.gradient(smooth)
    gradient = np.hypot(gx, gy)
    nonzero = gradient[gradient > 0.002]
    scale = np.percentile(nonzero, 85) if len(nonzero) else 1
    features = np.clip(gradient / max(float(scale), 0.015), 0, 1)
    yy, xx = np.mgrid[-1:1:complex(size), -1:1:complex(size)]
    circle = xx * xx + yy * yy <= 1
    face = np.exp(-((xx / 0.64) ** 2 + ((yy - 0.18) / 0.65) ** 2))
    # A deliberate high-contrast rendering variant: the weak contrast of stone
    # needs denser eye/cheek/mouth bands to remain legible as physical lines.
    desired = np.clip((1.35 * (1 - smooth) + 0.12 * features)*density_scale, 0, 1)
    desired[~circle] = 0
    weights = (1 + 3.5 * features + 2.0 * face).astype(np.float32).ravel()
    desired = desired.astype(np.float32).ravel()
    ink = np.zeros(size * size, dtype=np.float32)

    theta = np.arange(pin_count) * (2 * math.pi / pin_count) - math.pi / 2
    pins = np.column_stack((np.cos(theta), np.sin(theta)))
    positions = np.rint((pins + 1) * (size - 1) / 2).astype(np.int32)
    min_gap = 12
    max_length = size + 2
    pairs, raster, lengths = [], [], []
    for first in range(pin_count):
        for last in range(first + 1, pin_count):
            gap = last - first
            if min(gap, pin_count - gap) < min_gap:
                continue
            a, b = positions[first], positions[last]
            count = int(np.ceil(np.max(np.abs(b - a)))) + 1
            xy = np.rint(np.linspace(a, b, count)).astype(np.int32)
            ids = np.unique(xy[:, 1] * size + xy[:, 0])
            pairs.append((first, last))
            raster.append(ids)
            lengths.append(float(np.linalg.norm(b - a)))
    indices = np.zeros((len(pairs), max_length), dtype=np.int32)
    valid = np.zeros_like(indices, dtype=np.float32)
    strengths = np.zeros(len(pairs), dtype=np.float32)
    # Area of a 0.30 mm opaque line, distributed over the raster samples.
    coverage = 0.30 / 140 * size
    for row, ids in enumerate(raster):
        indices[row, :len(ids)] = ids
        valid[row, :len(ids)] = 1
        strengths[row] = coverage * lengths[row] / len(ids)
    transmission = np.exp(-strengths[:, None])
    costs = np.asarray(lengths, dtype=np.float32) + 6 / 140 * size
    active = np.ones(len(pairs), dtype=bool)
    selected = []
    for _ in range(line_count):
        existing_transmission = np.exp(-ink[indices])
        existing = 1 - existing_transmission
        addition = existing_transmission * (1 - transmission) * valid
        residual = desired[indices] - existing
        improvements = (2 * addition * residual - addition * addition) * weights[indices]
        scores = improvements.sum(axis=1) / costs
        scores[~active] = -np.inf
        best = int(np.argmax(scores))
        if not np.isfinite(scores[best]) or scores[best] <= 0:
            break
        active[best] = False
        chosen = raster[best]
        ink[chosen] += strengths[best]
        selected.append(list(pairs[best]))

    # Order disconnected winners by nearest available rim endpoint. Selection is
    # independent of this routing, so a difficult endpoint cannot halt fitting.
    ordered = []
    current = 0
    while selected:
        candidates = [(min(abs(current - edge[side]), pin_count - abs(current - edge[side])), i, side)
                      for i, edge in enumerate(selected) for side in (0, 1)]
        _, index, side = min(candidates)
        edge = selected.pop(index)
        if side:
            edge.reverse()
        ordered.append(edge)
        current = edge[1]
    rendered = 1 - np.exp(-ink)
    error = float(np.sqrt(np.mean(((rendered - desired) ** 2)[circle.ravel()])))
    return {
        "pins": pins.tolist(), "edges": ordered,
        "metrics": {
            "algorithm": "global feature-weighted perceptual opaque-coverage greedy",
            "line_budget": int(line_count), "line_count": len(ordered),
            "working_size": size, "working_strand_coverage": coverage,
            "target_tonal_density_gain": 1.35, "target_feature_density_gain": 0.12,
            "density_scale": density_scale,
            "working_target_rmse": error, "min_pin_gap": min_gap, "seed": int(seed),
            "stopping_rule": "stop when no unused global chord improves feature-weighted area-average error",
            "limitations": "area-average overlap is approximate; no sag, weld buildup or nozzle-collision model",
        },
    }
