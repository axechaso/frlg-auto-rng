"""Optional center-first trials. Receives only the verified card history.

All model assumptions precede the next trial. A single observed ID can
correspond to several possible timings. Keep those hypotheses separate.
"""

from collections import Counter
from dataclasses import replace

from .alignment import matches
from .calibration import Candidate
from .model import public_model, seed_delta
from .plan import WindowEvidence, keys
from .timing import keyboard, ms, page_jump, signed
from .title_seeds import local_seed
from .window_grid import _geometry, _initial, _windows


def _slot(t):
    return t.mode, t.title_delay, t.title_aim


# Signed changes relative to an unchanged entry, holding all navigation fixed.
# Alternate hypotheses have an explicit cost. No per-ID constants are used.
PULSES = {
    "head": {
        "-": [(0, 0)],
        "24/START/3": [(-6, 0.7), (-8, 2.5)],
        "24/A/2": [(-14, 1.4), (-9, 2.3)],
        "22/START/4": [(-1, 1.6)],
        "23/START/3": [(-1, 2.4), (-8, 2.9)],
    },
    "tail": {
        "-": [(0, 0)],
        "24/START/3": [(6, 0.55)],
        "24/A/2": [(14, 1.8), (9, 2.4)],
        "23/START/3": [(8, 1.65), (1, 2.1), (6, 3.0)],
    },
}


def _matched(t):
    model = public_model()
    if t.width:
        return

    def marks(side):
        current = getattr(t, side)
        reference, _ = model.effect(t.f1, t.f2, side, current, allow_prior=False)
        yield current, 0
        if reference is None:
            return
        for button in ("-", "24/START/3", "24/A/2", "22/START/4", "23/START/3"):
            if button == current:
                continue
            val, _ = model.effect(t.f1, t.f2, side, button, allow_prior=False)
            if val is not None:
                yield button, val - reference

    for h, a in marks("head"):
        for k, b in marks("tail"):
            diff = int(t.head != h) + int(t.tail != k)
            if diff:
                yield replace(t, head=h, tail=k), a + b, 0.32 * diff, "paired_public"


def _controls(t):
    yield from _matched(t)
    yield t, 0, 0, "same"
    for name in ("head", "tail"):
        if name == "tail" and t.width:
            continue
        k = getattr(t, name)
        if k == "-":
            for key, modes in PULSES[name].items():
                if key == "-":
                    continue
                for step, penalty in modes:
                    yield replace(t, **{name: key}), step, penalty, name
        else:
            for step, penalty in PULSES[name].get(k, []):
                yield replace(t, **{name: "-"}), -step, penalty + 1.6, "undo_" + name
                for key, modes in PULSES[name].items():
                    if key in ("-", k):
                        continue
                    change, risk = modes[0]
                    yield (
                        replace(t, **{name: key}),
                        change - step,
                        penalty + risk + 1.25,
                        "switch_" + name,
                    )
    if t.head == t.tail == "-" and not t.width:
        for a, b in (
            ("24/START/3", "23/START/3"),
            ("22/START/4", "24/START/3"),
            ("24/A/2", "24/START/3"),
        ):
            ah, pa = PULSES["head"][a][0]
            at, pb = PULSES["tail"][b][0]
            yield replace(t, head=a, tail=b), ah + at, pa + pb + 1.6, "paired"


def _aim_fit(r):
    """The response is a single value, not a labelled seed. Heavy tails keep
    a weaker public baseline from creating spurious certainty about a title."""
    p, t = r.player, r.timing
    model = public_model()
    kb = keyboard(p)
    votes = Counter()
    # Preserve the same deterministic tie order as the experimental runs.
    order = {0: 0, 1: 1, -1: 2}

    def order_key(m):
        return tuple(order[i] for i in (m.title, m.menu, m.entry, m.confirm))

    for m in sorted(matches(r, radius=1, tolerance=64), key=order_key):
        j = m.title
        gap = m.menu - j
        if abs(gap) > 1:
            continue
        u = m.entry - m.menu
        w = m.interval
        x = t.f1 + u
        n = t.f2 + w
        if x + n not in model.h:
            continue
        d = seed_delta(x, int(m.conditional_seed, 16), p.gender, p.k + gap)
        prior = (
            (0.64 if j == 0 else 0.18)
            * (0.8 if gap == 0 else 0.1)
            * (0.7 if not u else 0.15)
            * (0.72 if not w else 0.14)
        )
        noise = 13 if page_jump(n, kb.pages + t.extra) else 8.5
        votes[d, u, w, j, gap] += prior * (1 + (m.residual / noise) ** 2) ** (-1.25)
    total = sum(votes.values())
    return {k: a / total for k, a in votes.items()}


def _try_openings(add, starters, target, sample, fit, used, counts):
    """Use an untapped pair or correct an inferred slip once."""
    for idx, c in enumerate(starters):
        t = c.timing
        q = counts[t.f1, t.f2]
        gap = max(0, c.merit - starters[0].merit)
        if q == 0:
            add(t, 5.8 + idx * 0.025 + min(2.5, gap * 0.47), c.origin, c.evidence)
        if q == 1 and idx < 7 and t in used:
            prev = next((r for r in sample if r.timing == t), None)
            if prev is None or not fit[prev]:
                continue
            v = max(fit[prev], key=fit[prev].get)
            _, u, w, j, _ = v
            if fit[prev][v] < 0.68 or not (u or w or j):
                continue
            if abs(signed(prev.actual - target)) < 28:
                continue
            mid = 32371 + ms(t.title_delay + t.title_aim)
            trial = replace(
                t, op=max(mid - 8, min(mid + 8, t.op - 5 * j)), begin=-4 * u, end=-4 * w
            )
            add(
                trial,
                5.35 + gap * 0.49,
                "correct_frame",
                c.evidence._replace(method="alignment", sources=(prev.source,)),
            )


def _probe_letter(add, row, ontime):
    """A new letter time has no known increment. Retain the previous reading."""
    p, t = row.player, row.timing
    seed = local_seed(t.mode, 1835 + t.title_delay + t.title_aim)
    if seed is None:
        return
    try:
        adjustment = seed_delta(t.f1, seed, p.gender, p.k)
    except ValueError:
        return
    mass = ontime[adjustment]
    if mass < 0.55:
        return
    first = keyboard(p).first
    trial = replace(t, letter=t.letter + 4 if t.letter <= first + 4 else t.letter - 4)
    proof = WindowEvidence(
        "unknown_L",
        (row.source,),
        (row.actual - adjustment) & 65535,
        adjustment,
        t.title_aim,
        f"{seed:04X}",
        support=(round(mass, 4),),
        scope="unknown_letter_effect",
    )
    add(trial, 4.5 + 1.1 * (1 - mass), "letter_probe", proof, predicted=row.actual)


def _retarget(add, target, r, weights, ontime, q, used, recent):
    """Keep offsets separate from inferred differences in the naming clocks."""
    t, p = r.timing, r.player
    delta = signed(target - r.actual)
    for estimate, mass in ontime.most_common(2):
        if mass < 0.22:
            continue
        raw = (r.actual - estimate) & 65535
        confidence = max(0, 1 - mass)
        for d, mode, op, j, seed, risk in _windows(t.f1, p.gender, p.k, centered=True):
            shift = signed(target - raw - d)
            if abs(shift) > 16:
                continue
            candidate = replace(t, mode=mode, op=op)
            same_title = _slot(candidate) == _slot(t)
            if same_title and d != estimate:
                # If the gap changed, undo the inferred phase shift once.
                # The name clock shares the OP origin, not the story origin.
                fits = [
                    (weight, a, g)
                    for (z, u, w, a, g), weight in weights.items()
                    if z == estimate and u == w == 0
                ]
                prob, jitter, gap = max(fits, default=(0.0, 0, 0))
                if q <= 2 and prob >= 0.58 and not shift and not t.story:
                    mark = 32371 + ms(t.title_delay + j)
                    cand = replace(
                        t,
                        op=max(mark - 8, min(mark + 8, t.op - 4 * jitter)),
                        story=-6 * (gap + jitter),
                        begin=max(-8, min(8, t.begin - 4 * (gap + jitter))),
                    )
                    add(
                        cand,
                        2.1 + confidence,
                        "correct_gap",
                        WindowEvidence(
                            "gap",
                            (r.source,),
                            raw,
                            d,
                            j,
                            f"{seed:04X}",
                            0,
                            (round(prob, 4),),
                        ),
                    )
                continue
            # Compare the same point of the 105-frame cycle before moving
            # either naming endpoint. Preserve the exact previously issued trim.
            aligned = (
                not same_title
                and j == t.title_aim
                and not shift
                and mass >= 0.60
                and q < 7
                and abs(delta) <= 120
                and weights.get((estimate, 0, 0, 0, 0), 0) >= 0.55
            )
            if aligned:
                candidate = replace(
                    candidate, op=t.op + ms(candidate.title_delay - t.title_delay)
                )
            if same_title:
                # Retain the original sub-frame offset for a one-button comparison.
                candidate = t
            for proposed, step, cost, reason in _controls(candidate):
                if step != shift:
                    continue
                # Do not reward repeated trial plans which differ only by an unused correction.
                if any(
                    _geometry(t0) == _geometry(proposed)
                    and _slot(t0) == _slot(proposed)
                    for t0 in used
                ):
                    continue
                supported = (
                    same_title
                    and step == 6
                    and mass >= 0.60
                    and t.tail == "-"
                    and proposed == replace(t, tail="24/START/3")
                    and q < 8
                )
                if (
                    q >= 4
                    and not aligned
                    and not supported
                    and not (same_title and abs(delta) <= 8 and q == 4)
                ):
                    continue
                if not aligned and not same_title and q >= 3:
                    continue
                if step and not same_title and (cost > 2.0 or abs(delta) > 40):
                    continue
                if same_title:
                    score = 0.25 + 0.75 * cost + 2.0 * confidence
                else:
                    score = 1.1 + cost + risk * 0.61 + 3.6 * confidence
                score += 0.82 * (q - 1) + 0.55 * max(0, q - 2) + 0.18 * int(not recent)
                if aligned:
                    score = 0.28 + 1.7 * confidence + 0.12 * (q - 1)
                if supported:
                    score = 0.6 + 2 * confidence + 0.18 * (q - 1)
                how = (
                    "local_pulse"
                    if same_title
                    else ("retitle" if not step else "adjust_both")
                )
                proof = WindowEvidence(
                    reason,
                    (r.source,),
                    raw,
                    d,
                    j,
                    f"{seed:04X}",
                    step,
                    (round(mass, 4),),
                )
                add(proposed, score, how, proof)


def centered_options(target, p, sample, used, counts, limit):
    """Prefer the ordinary title and exact same-clock contrasts."""
    offers = {}

    def add(t, score, reason, proof, *, predicted=target):
        if t in used or (t in offers and offers[t].merit <= score):
            return
        if t.f2 < keyboard(p).saved_minimum(t.letter, t.extra):
            return
        try:
            keys(p, t)
        except ValueError:
            return
        offers[t] = Candidate(t, predicted, round(score, 5), reason, proof)

    fit = {r: _aim_fit(r) for r in sample}
    starters = _initial(target, p, centered=True)
    _try_openings(add, starters, target, sample, fit, used, counts)
    for r in reversed(sample):
        t = r.timing
        delta = signed(target - r.actual)
        if abs(delta) > 430 or not fit[r]:
            continue
        q = counts[t.f1, t.f2]
        ontime = Counter()
        for (d, u, w, _, _), confidence in fit[r].items():
            if not (u or w):
                ontime[d] += confidence
        if not ontime:
            continue
        if q == 1 and 2 <= abs(delta) <= 14 and not t.width:
            _probe_letter(add, r, ontime)
        _retarget(add, target, r, fit[r], ontime, q, used, r == sample[-1])
    if not offers:
        for rank, c in enumerate(starters):
            add(
                c.timing,
                c.merit + 0.01 * rank + 4 * counts[c.timing.f1, c.timing.f2],
                c.origin,
                c.evidence,
            )

    return sorted(offers.values(), key=lambda c: (c.merit, c.timing.f2))[:limit]
