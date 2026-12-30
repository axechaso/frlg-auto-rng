"""Card-only controls for one player and device, in launch order."""
from collections import defaultdict
from dataclasses import dataclass, replace
from itertools import product
from statistics import median_low, median_high

from .timing import Timing, number, signed


@dataclass(frozen=True)
class Candidate:
    timing: Timing
    predicted: int
    merit: float
    origin: str
    evidence: tuple = ()

    def error(self, target):
        return signed(self.predicted - number(target))


def rank(candidate, target):
    """Reward exact hypotheses, breaking ties on support for the weaker control."""
    error = abs(candidate.error(target))
    strength = []
    if candidate.origin == "card_contrast":
        for item in candidate.evidence[2]:
            if isinstance(item, tuple) and item[0] == "cross_position":
                strength.append(item[1] / item[2])
    bonus = 1 if candidate.origin == "local_control_box" else (0 if error else 5)
    return candidate.merit - bonus, error, -min(strength, default=0), candidate.timing.f2


def coarse(row, target, model, prior=()):
    """Isolate a whole-frame slip even if the current fine control is unmodelled."""
    t = row.timing
    if abs(signed(row.actual - target)) < 4096 or t.begin or t.end:
        return
    # After title alignment, require a previous near-target anchor at the
    # same title, keyboard and nominal F1/F2. Only the two fine controls
    # may differ. Never borrow a different player's or console's clock.
    if t.op != 32371 and not any(
            r.player == row.player and r.source != row.source
            and r.timing.neutral() == t.neutral()
            and abs(signed(r.actual-target)) <= 32 for r in prior):
        return
    options = []
    for x, n in product((-1, 0, 1), repeat=2):
        trial = replace(t.neutral(), f1=t.f1+x, f2=t.f2+n)
        try:
            trial.validate(row.player)
            value = model.estimate(row.player, trial).value
        except (KeyError, ValueError):
            continue
        options.append((abs(signed(row.actual-value)), x, n, value))
    if len(options) < 5:
        return
    options.sort()
    gap, x, n, estimate = options[0]
    base = next((v for _, i, j, v in options if (i, j) == (0, 0)), None)
    if (not (x or n) or gap > 80 or options[1][0]-gap < 500
            or base is None or abs(signed(base-target)) > 20):
        return
    for step in (4, 7):
        yield Candidate(replace(t, begin=-step*x, end=-step*n), base, step/4,
                        "card_neighbor_neutral", (row.source, gap, x, n, estimate,
                         options[1][0], step, "neutral estimate only"))


def corrected_siblings(rows, target, model):
    """Test an earlier slipped pair again at a deadline that rescued its sibling."""
    for i, good in enumerate(rows):
        t = good.timing
        if not (t.begin or t.end) or abs(signed(good.actual-target)) > 10:
            continue
        before = replace(t, begin=0, end=0)
        for j in range(i-1, -1, -1):
            old = rows[j]
            if old.player != good.player or old.home != good.home or old.timing != before:
                continue
            match = next((c for c in coarse(old, target, model, rows[:j]) if c.timing == t), None)
            if not match:
                continue
            for k, other in enumerate(rows):
                if (other.player != good.player or other.home != good.home
                        or other.timing.neutral() != before.neutral() or other.timing == before
                        or abs(signed(other.actual-old.actual)) > 24):
                    continue
                for peer in coarse(other, target, model, rows[:k]):
                    if (peer.timing.begin, peer.timing.end) != (t.begin, t.end):
                        continue
                    estimate = (good.actual + signed(other.actual-old.actual)) % 65536
                    if abs(signed(estimate-target)) <= 4:
                        yield Candidate(peer.timing, estimate, -1, "corrected_sibling",
                                        (old.source, good.source, other.source, match.evidence[2:4]))
            break


def menu_trials(rows, target, model):
    """Try a separate story clock. A probe's number is a comparison baseline."""
    if len(rows) < 2:
        return
    last = rows[-1]
    t = last.timing
    distance = abs(signed(last.actual-target))
    if t.story:
        repeats = [r for r in rows if r.timing == t]
        if len(repeats) == 1 and distance > 20:
            yield Candidate(t, last.actual, -3, "menu_clock_recheck", (t.story, last.source))
        if len(repeats) >= 2 and abs(t.story) == 6:
            anchors = [r for r in rows if r.timing == replace(t, story=0)
                       and 32 < abs(signed(r.actual-target)) <= 1024]
            nearby = [r for r in repeats if 20 < abs(signed(r.actual-target)) <= 1024]
            if anchors and nearby and abs(signed(anchors[-1].actual-nearby[-1].actual)) >= 60:
                mid = replace(t, story=t.story//2)
                comp = min(anchors+nearby, key=lambda r: abs(signed(r.actual-target)))
                yield Candidate(mid, comp.actual, -3, "menu_clock_midpoint",
                                (mid.story, anchors[-1].source, nearby[-1].source))
        return
    if t.begin or not 90 <= distance <= 1024:
        return
    prev = rows[-2]
    corrected = (t.end and prev.timing == replace(t, end=0)
                 and any(c.timing == t for c in coarse(prev, target, model, rows[:-2])))
    # Two moderate misses in a calibrated neighbourhood can also motivate a probe.
    repeated = prev.timing.neutral() == t.neutral() and 90 <= abs(signed(prev.actual-target)) <= 1024
    if not (corrected or repeated):
        return
    near = [r.source for r in rows if r.timing.neutral() == replace(t.neutral(), end=0)
            and abs(signed(r.actual-target)) <= 10]
    if near:
        for offset in (-6, 6):
            yield Candidate(replace(t, story=offset), last.actual, -2,
                            "menu_clock_probe", (offset, prev.source, last.source, tuple(near)))


def boxes(rows, target):
    """Fill a missing pair of controls from three comparable visible cards."""
    groups = defaultdict(lambda: defaultdict(list))
    for r in rows:
        t = r.timing
        groups[t.neutral(), r.home][t.head, (t.tail, t.width)].append(r)
    for (base, home), grid in groups.items():
        possible = defaultdict(list)
        for (a, b), middle in grid.items():
            for (c, d), left in grid.items():
                if d != b or a == c:
                    continue
                for (e, f), right in grid.items():
                    if e != a or f == b or (c, f) in grid:
                        continue
                    trial = replace(base, head=c, tail=f[0], width=f[1])
                    for l, r, m in product(left, right, middle):
                        near = all(abs(signed(x-y)) <= 32 for x, y in (
                            (l.actual, m.actual), (r.actual, m.actual),
                            (m.actual, target), (l.actual, target), (r.actual, target)))
                        value = (l.actual+r.actual-m.actual) % 65536
                        possible[trial].append((near, value, l.source, r.source, m.source))
        for opt, evidence in possible.items():
            errors = [signed(v-target) for ok, v, *_ in evidence if ok]
            if not errors:
                continue
            low, high = min(errors), max(errors)
            mid = (median_low(errors)+median_high(errors))//2
            if abs(mid) > 4 or high-low > 12:
                continue
            rejected = len(evidence)-len(errors)
            cost = 2 + abs(mid) + min(3, 4*rejected/len(evidence)) + (high-low)/4
            yield Candidate(opt, (target+mid) % 65536, cost, "local_control_box",
                            (home, (low, high), rejected, len(evidence), tuple(evidence[:16])))


def _controls(t):
    return t.head, (t.tail, t.width)


def transfers(rows, target):
    """Transfer a measured replacement, including removing an existing tap.

    Require identical frame coordinates, keyboard, title and identity. Differences
    in the opposite control, HOME or deadlines carry a penalty. No transferred
    prediction is inserted into the observed effect table.
    """
    by_time = defaultdict(list)
    for row in rows:
        by_time[row.timing].append(row)
    groups = defaultdict(list)
    for t, attempts in by_time.items():
        if len({r.actual for r in attempts}) == 1 and abs(signed(attempts[-1].actual-target)) <= 32:
            groups[replace(t.neutral(), story=0, end=0)].append(attempts[-1])
    for group in groups.values():
        for old, new in product(group, repeat=2):
            a, b = old.timing, new.timing
            if a == b or a.neutral() != b.neutral():
                continue
            ca, cb = _controls(a), _controls(b)
            diff = [k for k in (0, 1) if ca[k] != cb[k]]
            delta = signed(new.actual-old.actual)
            if len(diff) != 1 or not 0 < abs(delta) <= 25:
                continue
            k, = diff
            for r in group:
                t = r.timing
                if _controls(t)[k] != ca[k]:
                    continue
                opt = replace(t, tail=b.tail, width=b.width) if k else replace(t, head=b.head)
                value = (r.actual + delta) % 65536
                error = abs(signed(value-target))
                if opt in by_time or error > 3 or error >= abs(signed(r.actual-target)):
                    continue
                flags = (old.home != new.home, old.home != r.home, a.end != t.end,
                         a.story != t.story, ca[1-k] != _controls(t)[1-k])
                yield Candidate(opt, value, 1+.5*sum(flags)+2*error, "control_transfer",
                                (t.story, r.source, old.source, new.source, k, delta, flags))
