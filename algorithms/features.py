"""Feature-preserving portrait fitting using globally selected opaque chords."""
from .coverage import fit


def solve(target, pin_count=240, line_count=1200, seed=0, density_scale=1.0):
    return fit(target, pin_count, line_count, seed, density=density_scale, style='features')
