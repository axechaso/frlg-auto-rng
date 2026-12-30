"""Shared title slots, route constraints and initial candidates. No device input."""

from collections import defaultdict
from functools import lru_cache
from typing import NamedTuple

from .calibration import Candidate
from .model import public_model, seed_delta, tail_key
from .plan import WindowEvidence, keys
from .timing import BASE, Timing, keyboard, ms, page_jump
from .title_seeds import LOCAL_KEYS, local_seed


class Window(NamedTuple):
    delta: int
    mode: str
    op: int
    aim: int
    seed: int
    penalty: float


def _geometry(t):
    return t.f1, t.f2, t.letter, t.extra, t.head, t.tail, t.width


@lru_cache(maxsize=1024)
def _windows(x, gender, k, centered=False):
    """Collapse adjacent equal seeds. Each experiment chooses its own trim."""
    options = []
    shifts = (0, -1, 1, 2, -2, 3, 4, 5) if centered else (0, 1, -1, 2, -2, 3, 4, 5)
    for delay in (0, 210) if centered else (0, 210, 105):
        for j in shifts:
            for mode in LOCAL_KEYS:
                index = 1835 + delay + j
                seed = local_seed(mode, index)
                if seed is None:
                    continue
                if j > -2 and seed == local_seed(mode, index - 1):
                    continue
                wide = seed == local_seed(mode, index + 1)
                try:
                    d = seed_delta(x, seed, gender, k)
                except ValueError:
                    continue
                if centered:
                    op = 32371 + ms(delay + j) + (0 if wide else -7)
                    risk = (
                        0.35 * (mode != "long")
                        + 0.5 * (mode == "start")
                        + 1.6 * (delay != 0)
                        + 0.35 * abs(j)
                        + 10 * (j != 0)
                        - 0.4 * wide
                    )
                else:
                    op = 32371 + ms(delay + j) + (7 if wide else 0)
                    if op - ms(delay) > 32460:
                        continue
                    risk = (
                        0.44 * (mode != "long")
                        + 0.22 * abs(j)
                        + 0.7 * (delay == 210)
                        + 3 * (delay == 105)
                        - 2.15 * wide
                    )
                options.append(Window(d, mode, op, j, seed, risk))
    return tuple(options)


@lru_cache(maxsize=24)
def _initial(target, p, centered=False):
    """Index candidate baselines by subtracting the title cost from the target.

    A card can refine an uncertain table entry. Reward points which have
    multiple ways of accommodating a small error without changing F1 or F2.
    """
    model = public_model()
    kb = keyboard(p)
    letters = defaultdict(set)
    for pos, letter in model.letters:
        if kb.first <= letter <= kb.first + 8:
            letters[pos].add(letter)
    pool = []
    totals = sorted(model.h)
    for x in sorted(model.s):
        aims = defaultdict(list)
        for w in _windows(x, p.gender, p.k, centered):
            aims[(target - w.delta) & 65535].append((w.penalty, w))
        if not aims:
            continue
        for total in totals:
            n = total - x
            if not kb.saved_minimum(kb.first) <= n <= 1600:
                continue
            for letter in sorted({kb.first} | letters.get(tail_key(x, n), set())):
                if kb.saved_minimum(letter) > n:
                    continue
                try:
                    ref = model.base(x, n, 0x2CD5, "male", 1240, kb.pages, letter)
                except ValueError:
                    continue
                for extra in range(4):
                    if kb.saved_minimum(letter, extra) > n:
                        break
                    change = page_jump(n, kb.pages + extra) - page_jump(n, kb.pages)
                    if extra and not change:
                        continue
                    raw = (ref.value + change) & 65535
                    for tap in (0, 6, -6) if centered else (0,):
                        z = (raw + tap) & 65535
                        if z not in aims:
                            continue
                        risk, w = min(aims[z])
                        t = Timing(
                            x,
                            n,
                            letter,
                            w.mode,
                            extra,
                            head="24/START/3" if tap < 0 else BASE,
                            tail="24/START/3" if tap > 0 else BASE,
                            op=w.op,
                        )
                        try:
                            keys(p, t)
                        except ValueError:
                            continue
                        if centered:
                            coverage = sum(
                                (z + k) & 65535 in aims for k in range(-12, 13, 2)
                            )
                            score = round(
                                3.25 * (x not in model.ms)
                                + 1.35 * (total not in model.mh)
                                + risk
                                + 2.2 * bool(page_jump(n, kb.pages + extra))
                                + 0.62 * extra
                                + 0.22 * (letter != kb.first)
                                + 0.8 * (tap > 0)
                                + 2.35 * (tap < 0)
                                - 0.10 * coverage
                                - 0.55 * ref.components[1].startswith("H_phase")
                                + 1.65 * ((n - 2 * (kb.pages + extra)) % 8 == 2),
                                5,
                            )
                            support = (coverage, ref.components)
                            origin = "initial_control" if tap else "initial"
                        else:
                            coverage = sum(
                                (z + k) & 65535 in aims for k in range(-16, 17, 2)
                            )
                            solid = sum(
                                any(a[0] < 2 for a in aims.get((z + k) & 65535, ()))
                                for k in range(-8, 9, 2)
                            )
                            score = round(
                                1.45 * ref.quality
                                + risk
                                + extra * 1.7
                                + (letter != kb.first) * 0.35
                                - 0.27 * coverage
                                - 0.35 * solid,
                                4,
                            )
                            support = (coverage, solid, ref.components)
                            origin = "reachable_table"
                        evidence = WindowEvidence(
                            "start" if centered else "fresh",
                            (),
                            raw,
                            w.delta,
                            w.aim,
                            f"{w.seed:04X}",
                            tap,
                            support,
                        )
                        pool.append(Candidate(t, target, score, origin, evidence))
                    if extra:
                        break
    return tuple(sorted(pool, key=lambda c: (c.merit, c.timing.f2)))
