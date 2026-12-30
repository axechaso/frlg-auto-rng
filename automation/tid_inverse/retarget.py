"""Hold a verified naming route fixed while exploring nearby title times."""

from collections import Counter, defaultdict
from dataclasses import replace
from typing import NamedTuple

from .alignment import matches
from .calibration import Candidate
from .model import public_model, seed_delta
from .recovery import _pulses
from .slips import explain
from .timing import keyboard, ms, number, signed
from .title_seeds import LOCAL_KEYS, local_seed


class TitleEvidence(NamedTuple):
    source: str
    actual: int
    supporting: tuple
    baseline: int
    delta: int
    tap: int
    tap_source: str
    delay: int
    aim: int
    seed: str
    scope: str = "conditional_only"


def _baselines(rows, home, model):
    """One possible baseline per card, or a unique agreement across cards.

    Keep all controls including L, optional pages and both supplements in
    the grouping key. Each card gives each possible baseline at most one vote.
    """
    groups = defaultdict(list)
    for row in rows:
        p, t = row.player, row.timing
        if row.home != home or t.story or t.head == "openB":
            continue
        if t.f2 < keyboard(p).saved_minimum(t.letter, t.extra):
            continue
        choices = matches(row, model=model)
        if not choices or any(h.interval or h.entry != h.menu for h in choices):
            continue
        if any("unknown" in h.effects for h in choices):
            # The existing tap is included in the measured baseline. Require
            # the wider slip fit to concur on a unique origin for these cards.
            seeds = {int(h.conditional_seed, 16) for h in choices}
            if (
                len(seeds) != 1
                or sum(
                    h.weight for h in explain(row, model) if not h.entry and not h.ok and h.seed in seeds
                )
                < 0.9
            ):
                continue
        values = set()
        for h in choices:
            change = seed_delta(t.f1, int(h.conditional_seed, 16), p.gender, p.k + h.menu - h.title)
            values.add((row.actual - change) % 65536)
        key = t.f1, t.f2, t.letter, t.extra, t.head, t.tail, t.width
        groups[key].append((row, values))

    for group in groups.values():
        votes = Counter(v for _, values in group for v in values)
        top = votes.most_common(2)
        for row, values in group:
            if len(values) == 1:
                value = next(iter(values))
                if votes[value] < top[0][1]:
                    continue
            elif top[0][1] >= 2 and top[0][0] in values and top[0][1] > top[1][1]:
                value = top[0][0]
            else:
                continue
            sources = tuple(r.source for r, vals in group if value in vals)
            yield row, value, sources


def _routes(row, value, sources, target, model):
    p, t = row.player, row.timing
    # Seed offset refers to a different table cell, not the nominal cell
    # at the centre of the 105-frame window. Keep OP within validated bounds.
    for delay in (0, 210, 105):
        for aim in (0, -1, 1, -2, 2, 3, 4):
            op = 32371 + ms(delay + aim)
            for mode in LOCAL_KEYS:
                seed = local_seed(mode, 1835 + delay + aim)
                if seed is None:
                    continue
                try:
                    delta = seed_delta(t.f1, seed, p.gender, p.k)
                except ValueError:
                    continue
                if abs(signed(value + delta - target)) > 22:
                    continue
                proposal = replace(t, mode=mode, op=op)
                for trial, step, confidence, kind in _pulses(proposal, model):
                    if signed(value + delta + step - target) or confidence < 0.6:
                        continue
                    try:
                        trial.validate(p)
                    except ValueError:
                        continue
                    if any(
                        getattr(trial, side) != getattr(t, side)
                        and model.effect(t.f1, t.f2, side, getattr(trial, side))[0] != step
                        for side in ("head", "tail")
                    ):
                        continue
                    risk = (
                        1.5 * (mode != t.mode)
                        + 2 * (delay != t.title_delay)
                        + abs(aim)
                        + 4 * (step != 0)
                        + 3 * (1 - confidence)
                        + 2 * (delay == 105)
                        - min(len(sources) - 1, 2)
                    )
                    proof = TitleEvidence(
                        row.source,
                        row.actual,
                        sources,
                        value,
                        delta,
                        step,
                        kind,
                        delay,
                        aim,
                        f"{seed:04X}",
                    )
                    yield Candidate(trial, target, risk, "phase_probe", proof)


def title_probes(goal, rows, model=None):
    """Return unused conditional plans only. Empty means no supported plan."""
    target = number(goal)
    rows = tuple(rows)
    if not rows:
        return []
    if len({r.source for r in rows}) != len(rows) or len({r.player for r in rows}) != 1:
        raise ValueError("请使用同一身份且来源不重复的读卡记录")
    p = rows[-1].player
    if p.reference or p.device != "ns1-fr-en" or any(r.actual == target for r in rows):
        return []
    home = Counter(r.home for r in reversed(rows[-12:])).most_common(1)[0][0]
    if not home:
        return []
    used = {r.timing for r in rows}
    pool = {}
    model = model or public_model()
    for row, value, sources in _baselines(rows, home, model):
        if abs(signed(row.actual - target)) > 450:
            continue
        for c in _routes(row, value, sources, target, model):
            if c.timing not in used and (c.timing not in pool or c.merit < pool[c.timing].merit):
                pool[c.timing] = c
    return sorted(pool.values(), key=lambda c: c.merit)
