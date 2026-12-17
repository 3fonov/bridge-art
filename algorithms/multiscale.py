"""Portrait fitting retaining broad tones and two bands of local dark detail."""
from .coverage import fit


def solve(target, pin_count=240, line_count=1200, seed=0):
    return fit(target, pin_count, line_count, seed, style='multiscale')
