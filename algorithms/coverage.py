"""Global chord fitting with reversible, subpixel opaque-area coverage.

Only geometry is cached. The reverse pixel/chord index lets a changed pixel
update every affected candidate without rescanning the entire chord bank.
This is an area-average image model, not a filament sag simulation.
"""
from dataclasses import dataclass
from functools import lru_cache
import math
import time

import numpy as np
from PIL import Image, ImageFilter


@dataclass(frozen=True)
class ChordBank:
    pins: np.ndarray
    pairs: np.ndarray
    pixels: np.ndarray
    coverage: np.ndarray
    owners: np.ndarray
    starts: np.ndarray
    reverse: np.ndarray
    offsets: np.ndarray
    lengths: np.ndarray
    min_gap: int


@lru_cache(maxsize=1)
def chord_bank(size, pin_count):
    angles = np.arange(pin_count) * (2 * math.pi / pin_count) - math.pi / 2
    pins = np.column_stack((np.cos(angles), np.sin(angles)))
    positions = (pins + 1) * (size - 1) / 2
    # An angular limit, independent of the number of pins. The previous draft
    # limit of 12/80 pins excluded every chord shorter than about 64 mm.
    min_gap = max(2, math.ceil(pin_count * .035))
    pixel_rows, coverage_rows, owner_rows, pairs, lengths = [], [], [], [], []
    starts = [0]
    strand_width = .30 / 140 * (size - 1)
    for first in range(pin_count):
        for last in range(first + 1, pin_count):
            if min(last - first, pin_count - last + first) < min_gap:
                continue
            length = float(np.linalg.norm(positions[last] - positions[first]))
            # A 60° chord is exactly half the diameter. Match solver.js even
            # when trig rounding puts its length just above an integer step.
            count = math.ceil(length * 2 - 1e-10) + 1
            points = np.linspace(positions[first], positions[last], count)
            lower = np.floor(points).astype(np.int32)
            fraction = points - lower
            ids, weights = [], []
            for dx, dy in ((0, 0), (0, 1), (1, 0), (1, 1)):
                xy = np.clip(lower + (dx, dy), 0, size - 1)
                ids.append(xy[:, 1] * size + xy[:, 0])
                weights.append((fraction[:, 0] if dx else 1 - fraction[:, 0]) *
                               (fraction[:, 1] if dy else 1 - fraction[:, 1]))
            pixels, inverse = np.unique(np.concatenate(ids), return_inverse=True)
            coverage = np.bincount(inverse, weights=np.concatenate(weights) *
                                   strand_width * length / count).astype(np.float32)
            nonzero = coverage > 0
            pixels, coverage = pixels[nonzero], coverage[nonzero]
            pixel_rows.append(pixels.astype(np.int32))
            coverage_rows.append(coverage)
            owner_rows.append(np.full(len(pixels), len(pairs), dtype=np.int32))
            pairs.append((first, last))
            lengths.append(length)
            starts.append(starts[-1] + len(pixels))
    pixels = np.concatenate(pixel_rows)
    reverse = np.argsort(pixels, kind='stable').astype(np.int32)
    offsets = np.r_[0, np.bincount(pixels, minlength=size * size).cumsum()]
    result = ChordBank(pins, np.asarray(pairs, dtype=np.int32), pixels,
                       np.concatenate(coverage_rows), np.concatenate(owner_rows),
                       np.asarray(starts), reverse, offsets,
                       np.asarray(lengths, dtype=np.float32), min_gap)
    for value in vars(result).values():
        if isinstance(value, np.ndarray):
            value.flags.writeable = False
    return result


def _blur(values, radius):
    # Pillow GaussianBlur does not accept floating-point images.
    image = Image.fromarray(np.uint8(np.clip(values, 0, 1) * 255))
    return np.asarray(image.filter(ImageFilter.GaussianBlur(radius)), dtype=np.float32) / 255


def portrait_objective(target, size, style, density):
    image = Image.fromarray(np.asarray(target, dtype=np.float32))
    gray = np.asarray(image.resize((size, size), Image.Resampling.BOX), dtype=np.float32)
    yy, xx = np.mgrid[-1:1:complex(size), -1:1:complex(size)]
    disk = xx * xx + yy * yy <= 1
    # A soft crop-relative attention field, not a face detector or segmentation.
    face = np.exp(-((xx / .65) ** 4 + ((yy - .22) / .75) ** 4))
    smooth = _blur(gray, .55)
    detail = np.maximum(_blur(gray, size / 24) - smooth, 0)
    fine = np.maximum(_blur(gray, size / 64) - smooth, 0)
    darkness = np.maximum(1 - smooth, 0)
    if style == 'features':
        desired = .72 * darkness ** .85 + 3.5 * detail
    elif style == 'multiscale':
        desired = .85 * darkness ** .9 + 1.8 * detail + 2.0 * fine
    else:
        desired = darkness ** .85 + .8 * detail
    # Compress flat peripheral masses; retain the centre and weak dark details.
    desired = np.clip(desired * density * (.65 + .35 * face), 0, .95)
    desired[~disk] = 0
    contrast = np.abs(smooth - _blur(gray, size / 48))
    local_detail = np.clip(contrast / (.025 + _blur(contrast, size / 16)), 0, 2)
    feature_gain = {'features': 2.0, 'multiscale': 1.2, 'tonal': .3}[style]
    # A small isolated dark feature (e.g. a pale lip) must compete with a large
    # black mass. Normalise by its neighbourhood, rather than rewarding only
    # the strongest absolute gradients in hair, glasses and background.
    local_mass = _blur(desired, size / 10)
    rarity = np.clip(desired / (.12 + local_mass), 0, 3) ** 3
    weights = (.1 + 3 * face) * (.15 + rarity) * (1 + .5 * feature_gain * local_detail)
    weights[~disk] = 0
    return desired.ravel(), weights.ravel().astype(np.float32), disk.ravel()


def fit(target, pin_count=240, line_count=1200, seed=0, density=1., style='tonal'):
    started = time.monotonic()
    target = np.asarray(target, dtype=np.float32)
    if target.ndim != 2 or target.shape[0] != target.shape[1] or target.shape[0] < 32:
        raise ValueError('target must be a square grayscale array at least 32 pixels wide')
    if not np.isfinite(target).all() or target.min() < 0 or target.max() > 1:
        raise ValueError('target must contain finite grayscale in [0, 1]')
    if not isinstance(pin_count, int) or not 32 <= pin_count <= 480 or not isinstance(line_count, int) or not 1 <= line_count <= 5000:
        raise ValueError('Need 32–480 pins and 1–5000 lines')
    if not math.isfinite(density) or not .1 <= density <= 1.5:
        raise ValueError('Density scale must be 0.1–1.5')
    size = min(96, target.shape[0])
    desired, weights, disk = portrait_objective(target, size, style, density)
    # Avoid allocating the bank for white/no-detail photos.
    if not np.any(desired):
        angles = np.arange(pin_count) * (2 * math.pi / pin_count) - math.pi / 2
        return dict(pins=np.column_stack((np.cos(angles), np.sin(angles))).tolist(),
                    edges=[], metrics=dict(algorithm=style, line_count=0))
    bank = chord_bank(size, pin_count)
    pixels, c, owners = bank.pixels, bank.coverage, bank.owners
    c2 = c * c
    canvas = np.zeros(size * size, dtype=np.float32)
    u, v = 2 * weights * desired, weights.copy()
    scores = np.bincount(owners, weights=c * u[pixels] - c2 * v[pixels], minlength=len(bank.pairs))
    used = np.zeros(len(bank.pairs), dtype=bool)
    selected = []

    def update(index, remove=False):
        nonlocal scores
        section = slice(bank.starts[index], bank.starts[index + 1])
        px, cv = pixels[section], c[section]
        old_u, old_v = u[px].copy(), v[px].copy()
        if remove:
            canvas[px] = np.clip((canvas[px] - cv) / (1 - cv), 0, 1)
        else:
            canvas[px] += (1 - canvas[px]) * cv
        u[px] = 2 * weights[px] * (desired[px] - canvas[px]) * (1 - canvas[px])
        v[px] = weights[px] * (1 - canvas[px]) ** 2
        du, dv = np.zeros_like(u), np.zeros_like(v)
        du[px], dv[px] = u[px] - old_u, v[px] - old_v
        affected = np.concatenate([bank.reverse[bank.offsets[p]:bank.offsets[p + 1]] for p in px])
        ap = pixels[affected]
        delta = c[affected] * du[ap] - c2[affected] * dv[ap]
        scores += np.bincount(owners[affected], weights=delta, minlength=len(bank.pairs))

    def best_unused():
        available = scores.copy()
        available[used] = -np.inf
        best = int(np.argmax(available))
        return best, available[best]

    initial_error = float(np.sum(weights * desired ** 2))
    for _ in range(line_count):
        best, gain = best_unused()
        if gain <= 1e-7:
            break
        selected.append(best)
        used[best] = True
        update(best)
    greedy_error = float(np.sum(weights * (desired - canvas) ** 2))
    # Replace early choices after the other strands are in place. Pure greedy
    # selection cannot undo a long band that later obscures a small feature.
    replacements = 0
    for i, previous in enumerate(selected):
        used[previous] = False
        update(previous, remove=True)
        best, gain = best_unused()
        if gain <= 1e-7:
            selected[i] = None
        else:
            selected[i] = best
            used[best] = True
            update(best)
        replacements += int(selected[i] != previous)
    edges = [bank.pairs[i].tolist() for i in selected if i is not None]
    return dict(pins=bank.pins.tolist(), edges=edges, metrics=dict(
        algorithm=f'global {style} opaque-area fit with chord replacement',
        working_size=size, pin_count=pin_count, min_pin_gap=bank.min_gap,
        requested_line_limit=line_count, line_count=len(edges), density_scale=density,
        strand_diameter_mm=.30, aperture_mm=140., replacements=replacements,
        initial_weighted_error=initial_error, greedy_weighted_error=greedy_error,
        final_weighted_error=float(np.sum(weights * (desired - canvas) ** 2)),
        model_rmse=float(np.sqrt(np.mean((desired[disk] - canvas[disk]) ** 2))),
        seed=int(seed), elapsed_seconds=round(time.monotonic() - started, 3),
        stopping_rule='no unused chord reduces weighted opaque-area error',
        limitations='Area-average overlap approximation; no face detection, sag or weld simulation'))
