"""Follow the same garment material across posed meshes. Requires NumPy and SciPy."""

from dataclasses import dataclass
import math

import numpy as np
from scipy.spatial import ConvexHull, QhullError


def xyz(values, shape):
    a = np.asarray(values, dtype=float)
    if a.shape != shape or not np.isfinite(a).all():
        raise ValueError(f"Expected finite coordinates of shape {shape}")
    return a


def unit(direction):
    d = xyz(direction, (3,))
    length = np.linalg.norm(d)
    if not 0 < length < math.inf:
        raise ValueError("Invalid limb axis")
    return d / length


@dataclass(frozen=True)
class Sample:
    width: float
    gap_degrees: float


@dataclass(frozen=True)
class Section:
    count: int
    ends: np.ndarray
    fractions: np.ndarray

    @classmethod
    def bind(cls, vertices, edges, origin, axis, *, keep=None):
        """Cut one isolated garment layer once. keep(points) may exclude a second limb."""
        v = xyz(vertices, (len(vertices), 3))
        e = np.asarray(edges)
        if (e.ndim != 2 or e.shape[1] != 2 or not np.issubdtype(e.dtype, np.integer)
                or np.any(e < 0) or np.any(e >= len(v))):
            raise ValueError("Expected pairs of vertex indices")
        a, b = np.unique(np.sort(e, axis=1), axis=0).T
        signed = (v - xyz(origin, (3,))) @ unit(axis)
        # Count a cut through an endpoint once, including a ring on the plane.
        cut = (np.sign(signed[a]) != np.sign(signed[b]))
        a, b = a[cut], b[cut]
        f = signed[a] / (signed[a] - signed[b])
        if keep is not None:
            mask = np.asarray(keep(v[a] + f[:, None] * (v[b] - v[a])))
            if mask.shape != f.shape or mask.dtype != bool:
                raise ValueError("Expected one boolean per intersection")
            a, b, f = a[mask], b[mask], f[mask]
        ends = np.stack([a, b], axis=1)
        at_vertex = (f == 0) | (f == 1)
        ends[at_vertex] = np.where(f[at_vertex] == 0, a[at_vertex], b[at_vertex])[:, None]
        ends, indices = np.unique(ends, axis=0, return_index=True)
        if len(ends) < 3:
            raise ValueError("Too few material points")
        return cls(len(v), ends, f[indices, None])

    def measure(self, vertices, origin, axis, *, max_gap):
        """Mean projected breadth in input units. Reject inadequate angular support."""
        if not 0 < max_gap < 180:
            raise ValueError("Specify a coverage limit in degrees between 0 and 180")
        v = xyz(vertices, (self.count, 3))
        a, b = self.ends.T
        points = v[a] + self.fractions * (v[b] - v[a])
        normal = unit(axis)
        side = unit(np.cross(normal, np.eye(3)[np.argmin(abs(normal))]))
        xy = (points - xyz(origin, (3,))) @ np.stack([side, np.cross(normal, side)]).T
        if np.any(np.all(xy == 0, axis=1)):
            raise ValueError("Section crosses its limb axis")
        angles = np.sort(np.arctan2(xy[:, 1], xy[:, 0]))
        gap = float(np.degrees(np.diff(angles, append=angles[0] + 2 * math.pi).max()))
        if gap > max_gap:
            raise ValueError(f"Unsupported section: {gap:.2f} degree gap exceeds {max_gap}")
        # Cauchy's formula. In two dimensions Qhull's area is the hull perimeter.
        try:
            return Sample(ConvexHull(xy).area / math.pi, gap)
        except QhullError as error:
            raise ValueError("Degenerate projected section") from error


def compare(widths, *, guard, engaged, returned, pictures):
    """Compare three half-open tick windows and changes on both clocks.

    Widths start at row zero. pictures maps each output picture to its source
    row, including any repeated pictures. Analyse one continuous shot at a time.
    """
    values = np.asarray(widths, dtype=float)
    rows = np.asarray(pictures)
    if (values.ndim != 1 or not np.isfinite(values).all() or np.any(values <= 0)
            or rows.ndim != 1 or len(rows) < 2 or not np.issubdtype(rows.dtype, np.integer)
            or np.any(rows[1:] < rows[:-1]) or rows[0] < 0 or rows[-1] >= len(values)):
        raise ValueError("Expected positive widths and ordered source rows for one shot")
    a, b = guard
    c, d = engaged
    e, f = returned
    if not all(isinstance(i, (int, np.integer)) for i in (a, b, c, d, e, f)):
        raise ValueError("Use integer row boundaries")
    if not 0 <= a < b <= c < d <= e < f <= len(values):
        raise ValueError("Expected ordered guard, engagement and return windows")

    def report(indices):
        def typical(start, end):
            window = indices[(indices >= start) & (indices < end)]
            if not len(window):
                raise ValueError("Window missing from cut")
            return float(np.median(values[window]))

        # Retain the original picture indices even when the shot includes a lead-in.
        selected = np.flatnonzero((indices >= a) & (indices < f))
        steps = np.diff(values[indices[selected]])

        def step(offset):
            i = int(selected[offset])
            return i, i + 1, float(steps[offset])

        return dict(guard=typical(a, b), engaged=typical(c, d), returned=typical(e, f),
                    growth=step(steps.argmax()) if steps.max() > 0 else None,
                    shrink=step(steps.argmin()) if steps.min() < 0 else None)

    return dict(ticks=report(np.arange(len(values))), pictures=report(rows))
