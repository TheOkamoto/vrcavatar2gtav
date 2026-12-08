"""
u2r_loose_verts.py
==================
Vertices that reach the build without any bone weight (loose lace tips, stray decorations).
"""

from typing import Dict, Sequence


def borrow_weights(coords: Sequence[Sequence[float]], loose: Sequence[int],
                   weighted: Dict[int, Dict[str, float]]) -> Dict[int, Dict[str, float]]:
    """Each loose vertex takes the weights of the nearest weighted vertex of the same mesh."""
    if not loose or not weighted:
        return {}
    import numpy

    donors = numpy.fromiter(weighted.keys(), dtype=numpy.int64)
    points = numpy.asarray(coords, dtype=numpy.float64)
    near = points[donors]
    return {int(row): dict(weighted[int(donors[((near - points[row]) ** 2).sum(axis=1).argmin()])]) for row in loose}
