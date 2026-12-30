"""Discrete two-event timing fit for TID cards. Standard library only.

Independent implementation of the statistics described by the v1.0.1
XORnado timing tool (see docs/tid-inverse.md). Inputs are hypotheses from
our own conditional FR model. There is no third-party game data in this fit.
"""
from dataclasses import dataclass
from functools import lru_cache
from itertools import product
from math import exp, floor, fsum, log, sqrt


@dataclass(frozen=True)
class Point:
    entry: int
    ok: int
    gap: int
    share: float

    @property
    def radius2(self):
        return self.entry**2 + self.ok**2


def single_card(hypotheses):
    """Condition on the scheduled title. Count each (entry, OK) cell once."""
    cells = {}
    for h in hypotheses:
        if h.title or abs(h.error) > 480 or abs(h.entry) > 15 or abs(h.ok) > 40:
            continue
        key = h.entry, h.ok
        cells[key] = min(abs(h.error), cells.get(key, 481))
    weights = {k: exp(-sum(x*x for x in k)/40 - gap/350) for k, gap in cells.items()}
    total = fsum(weights.values())
    return tuple(Point(*k, cells[k], weights[k]/total)
                 for k in sorted(weights, key=lambda x: (-weights[x], x)))


def offsets(t):
    # Both coordinates are absolute in the dialogue timeline. In contrast,
    # the host's end trim applies to a wait relative to the first edge.
    return t.begin * .06, (t.begin + t.end) * .06


def sample(points, applied):
    """Reject a distant best match before restricting the learning window."""
    if not points or points[0].radius2 > 700:
        return ()
    x, y = applied
    return tuple((p.entry-x, p.ok-y, p.gap) for p in points if abs(p.ok) <= 15)


# Latent means have independent Gaussian priors on the common mode and
# the difference. Evaluate a discrete probability mass over 21 x 21 pairs.
_AXIS = range(-10, 11)
_GRID = tuple(product(_AXIS, repeat=2))
_PRIOR = tuple(-((x+y)**2 / 128 + (x-y)**2 / 8) for x, y in _GRID)


@lru_cache(maxsize=2048)
def _kernel(center):
    return tuple(exp(-.5*((x-center)/2.5)**2) for x in _AXIS)


@lru_cache(maxsize=96)
def _likelihood(trial):
    # Separable kernels avoid 441 exponentials per possible explanation.
    columns = [(_kernel(x), _kernel(y), exp(-gap/350)) for x, y, gap in trial]
    return tuple(log(2e-5 + fsum(a[i]*b[j]*w for a,b,w in columns))
                 for i,j in product(range(21), repeat=2))


@lru_cache(maxsize=64)
def fit(trials):
    """Return marginal (mean, standard deviation) in game frames."""
    if not trials:
        return None
    logs = tuple(map(fsum, zip(_PRIOR, *map(_likelihood, trials[-20:]))))
    peak = max(logs)
    mass = tuple(exp(z-peak) for z in logs)
    total = fsum(mass)
    def marginal(axis):
        mean = fsum(coord[axis]*w for coord,w in zip(_GRID,mass))/total
        var = fsum((coord[axis]-mean)**2*w for coord,w in zip(_GRID,mass))/total
        return mean, sqrt(var)
    return marginal(0), marginal(1)


def correction(stats, applied):
    """Absolute desired trims converted back to changes in entry and wait."""
    if not stats:
        return 0., 0.
    dx, dy = (-(floor(mu + .5)) - now if spread < 1.5 and abs(mu) >= 1 else 0.
              for (mu, spread), now in zip(stats, applied))
    return dx, dy-dx
