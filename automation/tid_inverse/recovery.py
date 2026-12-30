"""Optional late-stage recovery from independent visual cards only.

Treat an inferred title and a pulse contrast as conditional hypotheses. Do
not use a measured seed, the host's predicted number, or diagnostic packets.
"""

from collections import Counter
from dataclasses import replace
from math import fsum

from .calibration import Candidate
from .model import public_model, seed_delta, tail_key, unique_mode
from .slips import explain
from .timing import BASE, TAPS, keyboard, ms, number, signed


def _pulses(t, model):
    yield t, 0, 1.0, "unchanged"
    for side in ("tail", "head"):
        if getattr(t, side) != BASE or (side == "tail" and t.width):
            continue
        for key in TAPS:
            if side == "tail":
                counts = model.tail.get((tail_key(t.f1, t.f2), key, 0))
                pool = model.pool.get(("tail", key, 0))
            else:
                counts = model.head.get((t.f1, key))
                pool = model.pool.get(("head", key))
            # Bound transfer across positions. One possible shift in a noisy
            # distribution is not sufficient to claim an exact forecast.
            votes = counts or pool
            if not votes or (not counts and sum(votes.values()) < 5):
                continue
            shift = unique_mode(votes)
            if not shift or votes[shift] * 2 < sum(votes.values()):
                continue
            confidence = votes[shift] / sum(votes.values())
            if not counts:
                confidence *= 0.8
            yield replace(t, **{side: key}), shift, confidence, ("paired" if counts else "pooled")


def options(goal, rows, model):
    """Propose only exact conditional forecasts for executable English plans."""
    if not rows:
        return
    p = rows[-1].player
    # The template measures HOME afresh on each boot. Condition on the
    # most common recent calibration, never pool observations across waits.
    # Resolve a count tie in favour of the most recent value.
    home = Counter(r.home for r in reversed(rows[-12:]) if r.player == p).most_common(1)[0][0]
    if p.reference or p.device != "ns1-fr-en" or not home:
        return
    target = number(goal)
    scope = [r for r in rows if r.player == p and r.home == home]
    if any(r.player == p and r.actual == target for r in rows):
        return
    used = {r.timing for r in rows if r.player == p}
    counts = Counter(replace(t, op=32371 + ms(t.title_delay)) for t in used)
    for r in reversed(scope):
        t = r.timing
        if (
            t.story
            or t.head == "openB"
            or abs(signed(r.actual - target)) > 512
            or t.f2 < keyboard(p).saved_minimum(t.letter, t.extra)
        ):
            continue
        try:
            fit = explain(r, model)
        except (ValueError, KeyError):
            continue
        if not fit or fit[0].entry or fit[0].ok or abs(fit[0].error) > 40:
            continue
        h = fit[0]
        support = fsum(x.weight for x in fit if x.seed == h.seed and not x.entry and not x.ok)
        if support < (0.80 if h.title else 0.55):
            continue
        try:
            old = seed_delta(t.f1, h.seed, p.gender, p.k)
        except ValueError:
            continue
        for delay in (0, 105, 210):
            nominal = replace(t, op=32371 + ms(delay))
            for mode, seed in nominal.title_seeds(p).items():
                if seed is None or seed == h.seed:
                    continue
                try:
                    change = seed_delta(t.f1, seed, p.gender, p.k) - old
                except ValueError:
                    continue
                if abs(signed(r.actual + change - target)) > 32:
                    continue
                same = delay == t.title_delay and mode == t.mode
                if same and not h.title:
                    continue
                # Try each distinct OP at most once and only move it when
                # a high-confidence neighbouring title supports the direction.
                base = replace(nominal, mode=mode)
                if h.title:
                    base = replace(base, op=base.op - 8 * h.title)
                for trial, step, conf, kind in _pulses(base, model):
                    if (
                        signed(r.actual + change + step - target)
                        or trial in used
                        or counts[replace(trial, op=nominal.op)] >= 2
                    ):
                        continue
                    try:
                        trial.validate(p)
                    except ValueError:
                        continue
                    label = (
                        "title_realign"
                        if same and not step
                        else "title_pulse"
                        if step
                        else "title_transfer"
                    )
                    merit = (
                        2 * (not same)
                        + 0.5 * (delay != t.title_delay)
                        + 3 * (step != 0)
                        + 3 * (1 - conf)
                        + 3 * (1 - support)
                    )
                    evidence = (
                        r.source,
                        r.actual,
                        h.title,
                        format(h.seed, "04X"),
                        format(seed, "04X"),
                        change,
                        step,
                        kind,
                        round(support, 5),
                        round(conf, 5),
                        "conditional_only",
                    )
                    yield Candidate(trial, target, merit, label, evidence)


def recovery(goal, rows, model=None):
    """Experimental alternatives, without changing the default ranking."""
    model = model or public_model()
    rows = tuple(rows)
    if len({r.source for r in rows}) != len(rows) or len({r.player for r in rows}) > 1:
        raise ValueError("请使用同一身份且来源不重复的读卡记录")
    pool = {}
    for c in options(goal, rows, model):
        if c.timing not in pool or pool[c.timing].merit > c.merit:
            pool[c.timing] = c
    return sorted(pool.values(), key=lambda c: c.merit)
