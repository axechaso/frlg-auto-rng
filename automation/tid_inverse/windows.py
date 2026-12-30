"""Experimental English FR search over nearby title cells and naming schedules.

No input driver or device readings here. A timing is a conditional prediction.
Use the issuer's actual OP for each card, including sub-frame adjustments.
"""

from collections import Counter, defaultdict
from dataclasses import replace
from itertools import chain
from math import exp

from .alignment import matches
from .calibration import Candidate
from .centered import centered_options
from .model import public_model, seed_delta
from .plan import WindowEvidence, keys
from .timing import BASE, keyboard, number, signed
from .window_grid import _geometry, _initial, _windows


def _fits(row):
    """Rank compatible shifts. These are model weights, not success probabilities."""
    weights = Counter()
    t = row.timing
    p = row.player
    for m in matches(row, radius=1, tolerance=26):
        gap = m.menu - m.title
        if abs(gap) > 1:
            continue
        u = m.entry - m.menu
        # Use only the range of the measured/predicted first-pass curves here.
        if t.f1 + t.f2 + u + m.interval not in public_model().h:
            continue
        delta = seed_delta(t.f1 + u, int(m.conditional_seed, 16), p.gender, p.k + gap)
        prior = (
            (0.6 if m.title == 0 else 0.23)
            * (0.78 if not gap else 0.14)
            * (0.66 if not u else 0.19)
            * (0.72 if not m.interval else 0.16)
        )
        weights[delta, u, m.interval, m.title, gap] += prior * exp(
            -abs(m.residual) / 10
        )
    total = sum(weights.values())
    return {key: v / total for key, v in weights.items()}


def _variants(t):
    """One optional control at a time. These are trials, not guaranteed deltas."""
    yield t, 0, 0, "fixed"
    if t.tail == BASE and not t.width:
        yield replace(t, tail="24/START/3"), 6, 1.5, "tail+6"
    if t.head == BASE:
        for key, step, penalty in [
            ("24/A/2", -9, 3.7),
            ("24/START/3", -6, 4.3),
            ("22/START/4", -1, 5.4),
        ]:
            yield replace(t, head=key), step, penalty, "head" + str(step)
    if t.head == "24/A/2" and t.tail == BASE and not t.width:
        yield replace(t, head=BASE), 9, 5.6, "remove_head"
    if t.tail == "24/START/3":
        yield replace(t, tail=BASE), -6, 2.0, "remove_tail"


def _support(rows, fits):
    """Only on-time name entry and confirmation can be carried over to a new title."""
    groups = defaultdict(dict)
    for r in rows:
        for (d, u, w, _, _), mass in fits[r].items():
            if u or w:
                continue
            key = _geometry(r.timing), (r.actual - d) & 65535
            groups[key][r] = groups[key].get(r, 0) + mass
    return groups


def _correct(t, dist):
    if not dist:
        return None
    _, u, w, dj, _ = max(dist, key=dist.get)
    if not (u or w or dj):
        return None
    b = max(-8, min(8, t.begin - 4 * u))
    e = max(-8, min(8, t.end - 4 * w))
    return replace(t, op=t.op - 5 * dj, begin=b, end=e)


def _based_on_cards(target, p, rows, fits, used, seen):
    for (_, base), votes in _support(rows, fits).items():
        confidence = max(votes.values())
        if confidence < 0.18:
            continue
        refs = tuple(r.source for r in votes)
        t = max(votes, key=votes.get).timing
        for d, mode, op, j, seed, risk in _windows(t.f1, p.gender, p.k):
            if abs(signed(base + d - target)) > 9:
                continue
            for trial, step, cost, kind in _variants(replace(t, mode=mode, op=op)):
                if signed(base + d + step - target):
                    continue
                key = _geometry(trial)
                prior = [
                    s
                    for s in used
                    if _geometry(s) == key
                    and s.mode == mode
                    and s.title_aim == j
                    and s.title_delay == trial.title_delay
                ]
                if len(prior) >= 2:
                    continue
                merit = (
                    cost
                    + 0.72 * risk
                    + (1 - confidence) * 5
                    + 0.45 * seen[t.f1, t.f2]
                    - 0.65 * min(2, len(refs) - 1)
                )
                if prior:
                    previous = next((q for q in rows if q.timing in prior), None)
                    if not previous:
                        continue
                    trial = _correct(trial, fits[previous])
                    if not trial:
                        continue
                    merit += 1.9
                detail = WindowEvidence(
                    kind, refs, base, d, j, f"{seed:04X}", step, (round(confidence, 5),)
                )
                yield Candidate(
                    trial,
                    target,
                    round(merit, 5),
                    "visual_title" if not step else "visual_title_control",
                    detail,
                )


def _fresh_options(fresh, rows, fits, used, seen):
    for rank, c in enumerate(fresh):
        t = c.timing
        gap = c.merit - fresh[0].merit
        merit = 7.25 + min(3.0, gap / 4) + 0.03 * rank + 6 * seen[t.f1, t.f2]
        yield replace(c, merit=round(merit, 5))
        # At most one new sub-frame correction for a high-ranked, missed point.
        if rank >= 4 or seen[t.f1, t.f2] != 1 or t not in used:
            continue
        row = next((r for r in rows if r.timing == t), None)
        if not row or not fits[row]:
            continue
        dist = fits[row]
        k = max(dist, key=dist.get)
        _, u, w, dj, _ = k
        prob = dist[k]
        if not (u or w or dj) or prob < 0.62:
            continue
        trial = replace(t, op=t.op - 4 * dj, begin=-4 * u, end=-4 * w)
        detail = c.evidence._replace(method="alignment", sources=(row.source,))
        merit = 7.0 + 0.7 * (1 - prob) + 0.4 * int(gap)
        yield Candidate(trial, c.predicted, round(merit, 5), "table_realign", detail)


def window_search(goal, player, rows=(), *, limit=3, rejected=(), prefer_center=False):
    """Return new title timings from a verified ledger, including rejected timings in the exclusion set.

    The experimental mode does not silently mix in a different search algorithm
    if none of the measured endpoint ranges cover this name or this target.
    """
    p = player
    target = number(goal)
    rows = tuple(rows)
    if p.reference or p.device != "ns1-fr-en":
        raise ValueError("标题窗口搜索仅支持 NS1 英文火红有档流程")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("显示数量应为 1 到 100")
    if any(r.player != p for r in rows) or len({r.source for r in rows}) != len(rows):
        raise ValueError("请使用同一身份且来源不重复的实测卡号")
    if any(r.actual == target for r in rows):
        return []
    used = set(rejected) | {r.timing for r in rows}
    seen = Counter((t.f1, t.f2) for t in used)
    home = Counter(r.home for r in reversed(rows[-12:]) if r.home).most_common(1)
    sample = [
        r
        for r in rows
        if home
        and r.home == home[0][0]
        and r.timing.f2 >= keyboard(p).saved_minimum(r.timing.letter, r.timing.extra)
        and not r.timing.story
        and r.timing.head != "openB"
    ]
    if prefer_center:
        return centered_options(target, p, sample, used, seen, limit)
    fits = {r: _fits(r) for r in sample}
    proposals = chain(
        _fresh_options(_initial(target, p), sample, fits, used, seen),
        _based_on_cards(target, p, sample, fits, used, seen),
    )
    best = {}
    for candidate in proposals:
        t = candidate.timing
        if t in used or (t in best and best[t].merit <= candidate.merit):
            continue
        try:
            keys(p, t)
        except ValueError:
            continue
        best[t] = candidate
    return sorted(best.values(), key=lambda c: (c.merit, c.timing.f2))[:limit]
