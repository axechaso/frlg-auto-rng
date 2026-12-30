"""Card-only inverse timing inference for the locally calibrated English FR route.

A candidate is an explanation, never a measurement. Entry and confirmation
share the story timeline. The second host wait is relative to the first one.
"""
from collections import defaultdict
from dataclasses import dataclass, replace
from functools import lru_cache
from math import fsum

from . import clock_bias
from .calibration import Candidate
from .model import seed_delta
from .timing import BASE, keyboard, ms, signed
from .title_seeds import local_seed


@dataclass(frozen=True)
class Hypothesis:
    title: int
    entry: int
    ok: int
    seed: int
    error: int
    weight: float

    @property
    def wait(self):
        return self.ok - self.entry


def _effect(model, x, n, t):
    # Unknown supplements should widen the fit, not invalidate a card.
    adjustment = uncertainty = 0
    for side, key, width in (("head", t.head, 0), ("tail", t.tail, t.width)):
        if key == BASE and not width:
            continue
        value, source = model.effect(x, n, side, key, width)
        adjustment += value or 0
        uncertainty += 3 if source == "paired_public" else 12
    return adjustment, uncertainty


@lru_cache(maxsize=96)
def _surface(model, p, f1, f2, letter, mode, extra, delay):
    kb = keyboard(p)
    pages = kb.pages + extra
    minimum = kb.minimum(letter, extra)
    grid = []
    for u in range(-15, 16):
        x = f1 + u
        if x not in model.s:
            continue
        offsets = []
        for j in (0, -1, 1):
            seed = local_seed(mode, 1835 + delay + j)
            if seed is None:
                continue
            try:
                offsets.append((j, seed, seed_delta(x, seed, p.gender, p.k)))
            except ValueError:
                continue
        for v in range(-40, 41):
            n = f2 + v - u
            if not minimum <= n <= 1600:
                continue
            # A missing output phase is not a zero or an interpolated entry.
            try:
                ref = model.base(x, n, 0x2CD5, "male", 1240, pages, letter, extended=True)
            except (KeyError, ValueError):
                continue
            grid.append((u, v, ref.value, ref.quality, offsets))
    return grid


@lru_cache(maxsize=128)
def explain(row, model):
    p, t = row.player, row.timing
    if p.reference or p.device != "ns1-fr-en":
        return ()
    possible = []
    for u, v, ref, quality, offsets in _surface(model, p, t.f1, t.f2, t.letter, t.mode, t.extra, t.title_delay):
        # Even an unknown fine adjustment has a much smaller scale than a frame.
        if min((abs(signed(row.actual-ref-d)) for _, _, d in offsets), default=65536) > 544:
            continue
        control, extra = _effect(model, t.f1+u, t.f2+v-u, t)
        scale = 8 + 2*quality + extra
        # Heavy tails allow large slips without letting a remote match dictate
        # a correction. Do not infer which title key was sent from a TID.
        prior = 1 / ((1 + u*u) * (1 + v*v) * (1 + (u-v)**2))
        for j, seed, delta in offsets:
            err = signed(row.actual - ref - delta - control)
            if abs(err) <= 480:
                weight = prior / ((1 + j*j) * (1 + (err/scale)**2)**2 * scale)
                possible.append(Hypothesis(j, u, v, seed, err, weight))
    total = fsum(a.weight for a in possible)
    return tuple(replace(a, weight=a.weight/total)
                 for a in sorted(possible, key=lambda a: -a.weight))


def describe_slips(row, model):
    options = explain(row, model)
    return dict(source=row.source, scope="conditional_only", alternatives=len(options),
                top=[dict(title=h.title, entry=h.entry, ok=h.ok, interval=h.wait,
                          seed=f"{h.seed:04X}", residual=h.error, weight=round(h.weight, 6))
                     for h in options[:5]])


def _clock_scope(r):
    t = r.timing
    return (r.player, r.home, t.op, t.mode, t.story, t.letter, t.extra, t.head == "openB")


def _agreement(options):
    """Check each action separately. A shared offset can leave the wait intact."""
    choices = clock_bias.single_card(options)
    if not choices or choices[0].radius2 > 700:
        return dict(entry=None, wait=None)
    h = choices[0]
    match = {}
    for attr, fixed in (("entry", h.entry), ("wait", h.ok-h.entry)):
        mass = defaultdict(float)
        for x in options:
            mass[getattr(x, attr)] += x.weight
        match[attr] = fixed if max(mass, key=mass.get) == fixed else None
    return match


def isolated_retry(goal, rows, model):
    """One unchanged replay after an isolated, well-supported interval slip.

    Do not infer a title seed from a successful card. The two independent
    timing fits only need to agree on the entry frame and the interval.
    """
    if len(rows) < 2:
        return
    hit, miss = rows[-2:]
    if (hit.player != miss.player or hit.timing != miss.timing
            or not hit.home or hit.home != miss.home or hit.actual != goal
            or abs(signed(miss.actual-goal)) < 4096):
        return
    evidence = []
    for row, expected in ((hit, (0,)), (miss, (-1,1))):
        options = explain(row, model)
        if not options or abs(options[0].error) > 40:
            return
        vote = _agreement(options)
        wait = vote["wait"]
        mass = fsum(h.weight for h in options if h.entry == 0 and h.wait == wait)
        if vote["entry"] != 0 or wait not in expected or mass < .90:
            return
        evidence.append((row.source, wait, round(mass,6)))
    yield Candidate(hit.timing, goal, 0, "isolated_interval_recheck", tuple(evidence))


def clock_history(rows, model):
    """Estimate persistent entry and OK errors without mixing title guesses."""
    if not rows or rows[-1].player.reference or rows[-1].player.device != "ns1-fr-en":
        return None
    last = rows[-1]
    scope = _clock_scope(last)
    used, trials = [], []
    top = None
    for row in reversed(rows):
        if _clock_scope(row) != scope:
            continue
        points = clock_bias.single_card(explain(row, model))
        if row is last and points:
            h = points[0]
            top = dict(entry=h.entry, ok=h.ok, gap=h.gap, share=round(h.share, 6),
                       alternatives=len(points))
        trial = clock_bias.sample(points, clock_bias.offsets(row.timing))
        if trial:
            used.append(row.source)
            trials.append(trial)
            if len(used) == 20:
                break
    stats = clock_bias.fit(tuple(trials))
    change = clock_bias.correction(stats, clock_bias.offsets(last.timing))
    return dict(scope="nominal_title_only", sources=used[::-1], last=top,
                last_accepted=last.source in used,
                agreement=_agreement(explain(last, model)),
                entry_ok=[dict(mean=round(mu, 6), sigma=round(sd, 6)) for mu,sd in stats or ()],
                delta_frames=dict(entry=round(change[0], 6), wait=round(change[1], 6)))


def _correction(items, attribute):
    # Each card contributes at most one vote, divided among its explanations.
    votes = defaultdict(float)
    for options in items:
        if not options or abs(options[0].error) > 80:
            continue
        for h in options:
            votes[getattr(h, attribute)] += h.weight
    total = fsum(votes.values())
    if total < 1.999:
        return 0
    for direction in (-1, 1):
        if votes[direction] >= .78 * total:
            return -4 * direction
    return 0


def consistent_clock(row, model, dx, dn):
    """Veto a confident single-seed proposal with contradicting alternatives."""
    if row.player.reference or row.player.device != "ns1-fr-en":
        return True
    options = explain(row, model)
    if not options:
        return False
    agreed = _agreement(options)
    if (dx and agreed["entry"] != dx) or (dn and agreed["wait"] != dn):
        return False
    return (abs(options[0].error) <= 80 and
            fsum(h.weight for h in options if h.entry == dx and h.wait == dn) >= .75)


def title_risk(row, model):
    """Do not move the title on the assumption that an ambiguous card was on time."""
    if row.player.reference or row.player.device != "ns1-fr-en":
        return 0
    options = explain(row, model)
    on_time = fsum(o.weight for o in options if not (o.title or o.entry or o.ok)
                   and abs(o.error) <= 40)
    return 0 if on_time >= .55 else 8


def delay_probe(goal, rows, model):
    """Try 105-frame-phase repeats only as conditional, testable contrasts."""
    if not rows or rows[-1].player.reference or rows[-1].player.device != "ns1-fr-en":
        return
    p, home = rows[-1].player, rows[-1].home
    scoped = [r for r in rows if r.player == p and r.home == home]
    for r in reversed(scoped):
        t = r.timing
        if (t.title_delay or t.story or t.head == "openB" or
                not 0 < abs(signed(goal-r.actual)) <= 200 or signed(goal-r.actual) % 2):
            continue
        if any(q.timing == t and q.actual != r.actual for q in scoped):
            continue
        before = t.title_seeds(p)[t.mode]
        try:
            initial = seed_delta(t.f1, before, p.gender, p.k)
        except ValueError:
            continue
        for frames in (105, 210):
            late = replace(t, op=t.op+ms(frames))
            for key, seed in late.title_seeds(p).items():
                if seed is None:
                    continue
                try:
                    delta = seed_delta(t.f1, seed, p.gender, p.k)-initial
                except ValueError:
                    continue
                value = (r.actual+delta) % 65536
                if value != goal:
                    continue
                fit = explain(r, model)
                support = fsum(h.weight for h in fit if h.title == h.entry == h.ok == 0
                               and abs(h.error) <= 32)
                if support < .55:
                    continue
                option = replace(late, mode=key)
                yield Candidate(option, value, 6 + frames/210 + (key!=t.mode), "delayed_title_probe",
                                (r.source,r.actual,f"{before:04X}",f"{seed:04X}",frames,
                                 delta,round(support,4),"conditional_unverified"))


def delay_alignment(goal, rows, model):
    """One alternate clock for a failed delayed prediction with a matching card.

    Require a second, visibly displaced card at the same F1, F2 and keyboard
    before testing the earlier host clock. No time is inferred from ID order.
    """
    if len(rows) < 3:
        return
    last = rows[-1]
    t = last.timing
    if (not t.title_delay or t.op - ms(t.title_delay) != 32371 or
            not 150 <= abs(signed(last.actual-goal)) <= 1024):
        return
    prior = [r for r in rows[:-1] if r.player == last.player and r.home == last.home]
    # Allow distinct title and fine buttons, but require identical frame
    # coordinates, menu, keyboard and host trims for both naming edges.
    peers = [r for r in prior if not r.timing.title_delay
             and replace(r.timing.neutral(), mode=t.mode, op=t.op) == t.neutral()
             and abs(signed(r.actual-last.actual)) <= 32]
    if not peers:
        return
    for old in delay_probe(goal, prior, model):
        if old.timing == t:
            yield Candidate(replace(t, op=t.op-8), old.predicted, 4, "delayed_clock_probe",
                            (old.evidence, last.source, peers[-1].source, -8, "alternate_clock_only"))
            return


def open_key_probe(goal, rows, model):
    """Change only the key closing the name prompt. Its cycle effect is unknown."""
    if not rows or rows[-1].player.reference or rows[-1].player.device != "ns1-fr-en":
        return
    for r in reversed(rows):
        t = r.timing
        gap = abs(signed(r.actual-goal))
        if not 0 < gap <= 2 or t != t.neutral() or title_risk(r, model):
            continue
        if any(q.timing == t and q.actual != r.actual for q in rows):
            continue
        alt = replace(t, head="openB")
        if any(q.timing == alt for q in rows):
            continue
        yield Candidate(alt, r.actual, 4+gap, "prompt_button_probe",
                        (r.source, "A", "B", "unknown_delta", describe_slips(r, model)))


def fine_probe(goal, rows, model):
    """Shift the whole navigation block on a confirmed, narrowly bracketed path.

    Do not invent a +/-1 cycle control. The unchanged prior card is the forecast.
    Prefer a position with an independently observed neutral vs tap contrast.
    """
    if not rows or rows[-1].player.device != "ns1-fr-en" or rows[-1].player.reference:
        return
    for row in reversed(rows):
        t = row.timing
        gap = abs(signed(row.actual-goal))
        if not 0 < gap <= 3 or t == t.neutral() or title_risk(row, model):
            continue
        peers = [r for r in rows if r.home == row.home and r.player == row.player]
        anchors = [r for r in peers if r.timing == t.neutral()]
        if (not anchors or len({a.actual for a in anchors}) != 1
                or not gap < abs(signed(anchors[0].actual-goal)) <= 16
                or any(r.timing == t and r.actual != row.actual for r in peers)):
            continue
        first = keyboard(row.player).first
        # START (cursor to OK) can move with navigation. Final A stays fixed.
        alt = replace(t, letter=t.letter+1 if t.letter < first+8 else t.letter-1)
        if any(r.timing == alt for r in rows):
            continue
        try:
            alt.validate(row.player)
        except ValueError:
            continue
        yield Candidate(alt, row.actual, 3+gap, "navigation_frame_probe",
                        (anchors[0].source, row.source, t.letter, alt.letter, describe_slips(row, model)))


def corrections(goal, rows, model):
    """Adjust only clocks supported by several cards from matching launches."""
    if not rows:
        return
    latest = rows[-1]
    t = latest.timing
    p = latest.player
    if p.reference or p.device != "ns1-fr-en":
        return
    common = [r for r in rows if _clock_scope(r) == _clock_scope(latest)
              and r.timing.neutral() == t.neutral()][-20:]
    if any(r.actual == goal for r in common):
        return
    group = [explain(r, model) for r in common]
    if not group[-1] or abs(group[-1][0].error) > 80:
        return
    yield from _bracket(goal, latest, rows, model, group[-1])
    if len(common) < 2:
        return
    try:
        estimate = model.estimate(p, t).value
    except (KeyError, ValueError):
        return
    if abs(signed(estimate-goal)) > 16:
        return
    for attr, field in (("title", "op"), ("entry", "begin"), ("wait", "end")):
        step = _correction(group, attr)
        if not step or getattr(group[-1][0], attr)*step >= 0:
            continue
        if attr != "title":
            if _agreement(group[-1])[attr] != getattr(group[-1][0], attr):
                continue
            # A fixed-title history can veto a contradictory adjustment.
            # It cannot select a seed or issue a multi-frame controller jump.
            bias = clock_history(rows, model)
            if (bias["last_accepted"] and len(bias["sources"]) >= 2
                    and bias["delta_frames"][attr] * step < 0):
                continue
        candidate = replace(t, **{field:getattr(t, field)+step})
        try:
            candidate.validate(p)
        except ValueError:
            continue
        yield Candidate(candidate, estimate, 3 + abs(signed(estimate-goal)), "joint_clock_probe",
                        (attr, step, tuple(r.source for r in common), describe_slips(latest, model)))


def _bracket(goal, last, rows, model, posterior):
    """Select an interior deadline rather than crossing an observed opposite edge."""
    t = last.timing
    slip = posterior[0].wait
    if (abs(slip) != 1 or sum(o.weight for o in posterior if o.wait == slip) < .90
            or _agreement(posterior)["wait"] != slip):
        return
    points = []
    # Do not let very old launches dominate a changed controller clock.
    for row in rows[-21:-1]:
        q = row.timing
        if (row.player != last.player or row.home != last.home
                or replace(q.neutral(), end=t.end) != t.neutral()):
            continue
        options = explain(row, model)
        if not options or abs(options[0].error) > 40:
            continue
        wait = options[0].wait
        if sum(o.weight for o in options if o.wait == wait) < .9 or _agreement(options)["wait"] != wait:
            continue
        points.append((row, wait))
    opposite = [r for r,w in points if w == -slip and (t.end-r.timing.end)*slip > 1]
    near = [r for r,w in points if not w and r.timing.head == t.head
            and r.timing.tail == t.tail and abs(signed(r.actual-goal)) <= 12]
    if not opposite or not near or len({r.actual for r in near}) != 1:
        return
    bound = min(opposite, key=lambda r: abs(r.timing.end-t.end))
    step = (abs(t.end-bound.timing.end)//2)*slip
    candidate = replace(t, end=t.end-step)
    reference = near[-1]
    yield Candidate(candidate, reference.actual, 1, "clock_bracket_probe",
                    (bound.source, reference.source, last.source, reference.timing.width,
                     t.width, -step, describe_slips(last, model)))
