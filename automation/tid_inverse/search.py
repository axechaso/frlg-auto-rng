"""Search declared timing paths and rank prospective tests. No seed is read."""
from collections import Counter, defaultdict
from dataclasses import replace
from itertools import product
from functools import lru_cache
from .path_index import PathIndex

from .calibration import Candidate, boxes, coarse, corrected_siblings, menu_trials, rank, transfers
from .model import EXTRA, public_model, seed_delta, tail_key
from .slips import (consistent_clock, corrections, delay_alignment, delay_probe, fine_probe,
                    isolated_retry, open_key_probe, title_risk)
from .timing import (BASE, TAPS, ENTRY_HOLDS, EN_SAVED_F2_MIN, Timing, keyboard,
                     number, page_jump, signed)


def bases(player, model):
    """Enumerate all legal frame pairs, not the 65536 targets for each pair."""
    kb = keyboard(player)
    minimum = kb.minimum(kb.first)
    totals = sorted(model.h)
    if not player.reference:
        totals += sorted(EXTRA)
    letter_map = defaultdict(set)
    for pos, letter in model.letters:
        if kb.first <= letter <= kb.first + 8:
            letter_map[pos].add(letter)
    for x in sorted(model.s):
        modes = []
        for mode, seed in player.seeds.items():
            try:
                modes.append((mode, seed_delta(x, seed, player.gender, player.k)))
            except ValueError:
                continue  # no inferred full-length or shortcut cost
        if not modes:
            continue
        for y in totals:
            n = y - x
            if n < minimum or n > 1600:
                continue
            # The initial letter is a soft preference, never a mod-9 exclusion.
            times = {kb.first} | letter_map.get(tail_key(x, n), set())
            for letter in sorted(times):
                if n < kb.minimum(letter):
                    continue
                ref = model.base(x, n, 0x2CD5, "male", 1240, kb.pages, letter,
                                 extended=not player.reference)
                change = page_jump(n, kb.pages)
                variants = [(0, 0)]
                if n % 2 and not player.reference:
                    for extra in range(1, 4):
                        if kb.minimum(letter, extra) > n:
                            break
                        d = page_jump(n, kb.pages + extra) - change
                        if d:
                            variants.append((extra, d))
                            break
                for extra, adjustment in variants:
                    value = ref.value + adjustment
                    penalty = ref.quality + (2 if adjustment > 0 else -2 if adjustment < 0 else 0)
                    for mode, delta in modes:
                        yield x, n, letter, mode, extra, (value + delta) % 65536, penalty


@lru_cache(maxsize=2)
def _paths(player, model):
    return PathIndex(bases(player, model), player.seeds, keyboard(player).first, _static_effects(model))


@lru_cache(maxsize=1)
def _static_effects(model):
    # Only observed actions belong in the table. Pooled suggestions and
    # controls derived from the user's cards still go through _controls.
    groups = []
    for side, source, actions in (
        ("head", model.head, [(k,0) for k in (*TAPS, *ENTRY_HOLDS)]),
        ("tail", model.tail, [(k,0) for k in TAPS]+[(BASE,w) for w in (1,2,5,6,23)]),
    ):
        result = {}
        for pos in {k[0] for k in source}:
            x,n = (pos,0) if side == "head" else (pos[0], pos[1]-pos[0])
            choices = [(BASE,0,0)]
            for key,width in actions:
                shift,_ = model.effect(x,n,side,key,width,allow_prior=False)
                if shift is not None:
                    choices.append((key,width,shift))
            if len(choices)>1:
                result[pos] = choices
        groups.append(result)
    return tuple(groups)


def _initial(index, target, model, limit, floor):
    """Rank static paths before constructing Timing objects for the winners."""
    heads,tails = _static_effects(model)
    neutral = ((BASE,0,0),)
    ordered = []
    # Scan every path with an observed control. A large raw gap can still
    # become an exact match. Their ordinal resolves equal ranks as before.
    for d in range(-36,37):
        raw = (target+d)&65535
        for code in index.special.get(raw, ()):
            row = index.unpack(code,raw)
            x,n,letter,mode,extra,_,quality = row
            if n < floor:
                continue
            cost = 12 + quality + (mode!="long")*2 + extra*1.25 + (letter!=index.first)*.25
            left = heads.get(x,neutral)
            right = tails.get(tail_key(x,n),neutral)
            for a,_,dh in left:
                for b,width,dt in right:
                    delta = dh + dt
                    residual = abs(signed(d+delta))
                    if residual > abs(d):
                        continue
                    risk = 2*(a!=BASE) + 2*(b!=BASE or width!=0)
                    merit = cost+risk+residual*3
                    ordered.append(((merit-(5 if not residual else 0),residual,n,code),
                                    row,a,b,width,delta,merit))
    # Non-adjustable paths at distance d>0 cost at least 12+3*d.
    # Check a complete ring before applying that bound, never part of a tie.
    for distance in range(37):
        for d in ((0,) if not distance else (-distance,distance)):
            raw = (target+d)&65535
            for code in index.buckets[raw] or ():
                row = index.unpack(code,raw)
                x,n,letter,mode,extra,_,quality = row
                if n < floor:
                    continue
                if x in heads or tail_key(x,n) in tails:
                    continue
                cost = 12+quality+(mode!="long")*2+extra*1.25+(letter!=index.first)*.25
                merit = cost+3*distance
                ordered.append(((merit-(5 if not distance else 0),distance,n,code),
                                row,BASE,BASE,0,0,merit))
        if len(ordered)>=limit:
            ordered.sort(key=lambda r:r[0])
            if ordered[limit-1][0][0] < 12+3*(distance+1):
                break
    ordered.sort(key=lambda r:r[0])
    result = {}
    for score,row,a,b,width,delta,merit in ordered:
        if score[0]>=131:
            break  # nearest_probe is now competitive, use exhaustive fallback
        x,n,letter,mode,extra,raw,_ = row
        t = Timing(x,n,letter,mode,extra,a,b,width)
        contrast = a!=BASE or b!=BASE or width!=0
        why = ("paired_public" if a!=BASE else "none",
               "paired_public" if b!=BASE or width else "none")
        result.setdefault(t, Candidate(t,(raw+delta)%65536,merit,
                                     "table_contrast" if contrast else "table",(raw,delta,why)))
        if len(result)==limit:
            return list(result.values())
    return None


def coverage(player, model=None):
    """Coverage of predicted numbers, not an accuracy metric."""
    count = 0
    seen = bytearray(65536)
    single = bytearray(65536)
    plain = bytearray(65536)
    for x, n, l, mode, extra, value, _ in bases(player, model or public_model()):
        count += 1
        seen[value] = 1
        if not extra:
            plain[value] = 1
            if mode == "long":
                single[value] = 1
    if not count:
        raise ValueError("no valid name window")
    found = [i for i, val in enumerate(seen) if val]
    gap = max(b - a for a, b in zip(found, found[1:] + [found[0] + 65536]))
    return dict(paths=count, nominal_single=sum(single), without_extra=sum(plain),
                distinct=len(found), worst_nearest=gap // 2)


def position(t, side):
    shared = (t.op, t.mode, t.begin, t.story)
    if side == "head":
        return shared + (t.f1,)
    return shared + (tail_key(t.f1, t.f2), t.letter, t.extra, t.end)


def effect_table(rows):
    """Only paired within-identity runs can teach a new correction."""
    pairs = defaultdict(list)
    data = defaultdict(list)
    for r in rows:
        t = r.timing
        for side in ("head", "tail"):
            neutral = replace(t, head=BASE) if side == "head" else replace(t, tail=BASE, width=0)
            pairs[r.player, neutral, side, r.home].append(r)
    for (player, neutral, side, home), group in pairs.items():
        bases_seen = [r for r in group if r.timing == neutral]
        for r in group:
            t = r.timing
            if t == neutral:
                continue
            action = (t.head, 0) if side == "head" else (t.tail, t.width)
            for prior in bases_seen:
                delta = signed(r.actual - prior.actual)
                data[player, position(t, side), side, action, home].append(
                    (delta, prior.source, r.source))
    return {key: values[0] for key, values in data.items()
            if len({v[0] for v in values}) == 1 and abs(values[0][0]) <= 32}


def _controls(t, player, model, learned, home, probes):
    left, right = [], []
    for side, dest in (("head", left), ("tail", right)):
        current = (t.head, 0) if side == "head" else (t.tail, t.width)
        if current != (BASE, 0):
            # The observed TID already includes this input. Its isolated
            # effect need not be known to try one tap at the other end.
            dest.append((*current, 0, 0, "on_card"))
            continue
        actions = [(BASE, 0), *((k, 0) for k in TAPS)]
        if side == "head":
            actions += [(k,0) for k in ENTRY_HOLDS]
        if side == "tail":
            actions += [(BASE, 1), (BASE, 2), (BASE, 5), (BASE, 6), (BASE, 23)]
        for action, width in actions:
            key = player, position(t, side), side, (action, width), home
            if key in learned:
                v, a, b = learned[key]
                dest.append((action, width, v, 0, ("local_pair", a, b)))
                continue
            v, why = model.effect(t.f1, t.f2, side, action, width, allow_prior=False)
            if v is not None:
                dest.append((action, width, v, 0 if why == "none" else 2, why))
                continue
            if not probes:
                continue
            pool = model.pool.get((side, action) if side == "head" else (side, action, width))
            if pool:
                # Competing modes remain hypotheses. One button plan can have
                # several outcomes, so don't pick the most convenient delta.
                ranks = pool.most_common()
                shift, count = ranks[0]
                if len(ranks) > 1 and count == ranks[1][1]:
                    continue
                dest.append((action, width, shift, 4 + 3*(1-count/sum(pool.values())) + (count<3)*4,
                             ("cross_position", count, sum(pool.values()), tuple(ranks))))
    for (a, _, dh, ah, sh), (b, width, dt, at, st) in product(left, right):
        if (isinstance(sh, tuple) and sh[0] == "cross_position" and
                isinstance(st, tuple) and st[0] == "cross_position"):
            continue
        new = replace(t, head=a, tail=b, width=width)
        yield new, dh + dt, ah + at, (sh, st)


def _on_card(goal, player, rows, model, learned):
    seen = Counter(r.timing for r in rows)
    # Two near cards for identical physical inputs should agree after the
    # title-only correction. Do not resolve a conflict by proximity to goal.
    titles = defaultdict(list)
    for row in rows:
        if abs(signed(row.actual-goal)) > 250:
            continue
        t = row.timing
        try:
            adj = seed_delta(t.f1, t.title_seeds(player)[t.mode], player.gender, player.k)
        except ValueError:
            continue
        titles[replace(t,mode="long"),row.home].append((row.actual-adj)%65536)
    for r in reversed(rows):
        t = r.timing
        error = signed(r.actual - goal)
        if not error:
            # An old hit can seed a later request, but must not permanently
            # force one timing after it starts missing again.
            last = next(z for z in reversed(rows) if z.timing==t)
            if last.actual==goal and last.home==r.home==rows[-1].home:
                yield Candidate(t, r.actual, -100, "previous_card", (r.source,))
            continue
        x, n = t.f1, t.f2
        if abs(error) > 250:
            continue
        # A seed contrast changes just the title. Keep offsets and keys fixed.
        for mode, seed in t.title_seeds(player).items():
            if mode == t.mode or seed is None:
                continue
            if len(set(titles[replace(t,mode="long"),r.home])) != 1:
                continue
            try:
                delta = (seed_delta(x, seed, player.gender, player.k)
                         - seed_delta(x, t.title_seeds(player)[t.mode], player.gender, player.k))
            except ValueError:
                continue
            if abs(signed(error + delta)) < abs(error) and abs(signed(error + delta)) <= 15:
                yield Candidate(replace(t, mode=mode), (r.actual + delta) % 65536,
                                3 + abs(signed(error + delta))*2 + title_risk(r, model),
                                "title_contrast", (r.source, delta))
        if abs(error) > 32:
            continue
        if seen[t] == 1 and abs(error) <= 3:
            yield Candidate(t, r.actual, 9 + abs(error), "repeat_for_alignment", (r.source,))
        # Vary one endpoint or add two independent contrasts to a neutral base.
        for opt, shift, risk, support in _controls(t, player, model, learned, r.home, True):
            if opt == t or opt in seen:
                continue
            residual = signed(error + shift)
            if abs(residual) < abs(error):
                yield Candidate(opt, (r.actual + shift) % 65536,
                                risk + 2*abs(residual), "card_contrast", (r.source, shift, support))
        kb = keyboard(player)
        if abs(error)<=15 and t==t.neutral():
            # No inferred cycle amount for a previously unseen hold duration.
            for i,alt in enumerate([replace(t,width=1),replace(t,head="hold24"),
                                    replace(t,width=2),replace(t,head="hold4")]):
                if alt not in seen:
                    yield Candidate(alt,r.actual,13+i+abs(error)/5,"width_probe",(r.source,))
                    break
        # The L window is position dependent, keep the card as a baseline.
        for distance in (4, -4, 1):
            alt = replace(t, letter=t.letter + distance)
            if kb.first <= alt.letter <= kb.first+8 and kb.minimum(alt.letter, alt.extra) <= n:
                yield Candidate(alt, r.actual, 11 + min(5, abs(error)), "letter_probe", (r.source,))


def _exit_probe(goal, player, rows, model, learned):
    """Use one exit measurement to distinguish alternative shifts.

    Restrict the trial to a stable card neighbourhood. If the target lies
    in a minority of the observed shifts, retain the modal forecast. For
    a tie report the unchanged card as a reference, never a chosen mode.
    """
    if player.reference:
        return
    groups = defaultdict(list)
    for row in rows:
        groups[row.timing.neutral(), row.home].append(row)
    for (base, home), group in groups.items():
        anchors = [r for r in group if r.timing.tail == BASE and not r.timing.width
                   and 0 < abs(signed(goal-r.actual)) <= 12]
        if (not any(r.timing == base for r in anchors)
                or len({r.timing.head for r in anchors}) < 2):
            continue
        for key in TAPS:
            tested = [r for r in group if r.timing.tail == key]
            if (len(tested) > 1
                    or (player, position(base, "tail"), "tail", (key, 0), home) in learned
                    or model.effect(base.f1,base.f2,"tail",key,0,allow_prior=False)[0] is not None):
                continue
            pool = model.pool.get(("tail", key, 0))
            if not pool or len(pool) < 2 or sum(pool.values()) < 5:
                continue
            ordered = pool.most_common()
            typical = ordered[0][0] if ordered[0][1] > ordered[1][1] else None
            for r in anchors:
                shift = signed(goal-r.actual)
                if shift not in pool or shift == typical:
                    continue
                if len({s.actual for s in group if s.timing == r.timing}) != 1:
                    continue
                estimate = r.actual if typical is None else (r.actual + typical) % 65536
                trial = replace(r.timing, tail=key)
                if tested:
                    # A single outlier far outside all sampled tap effects
                    # does not measure this exit. Recheck it at most once.
                    if (tested[0].timing == trial and abs(signed(tested[0].actual-r.actual)) >= 4096
                            and sum(s.timing == trial for s in rows) == 1):
                        yield Candidate(trial, estimate, 7, "exit_clock_recheck",
                                        (r.source, tested[0].source, shift, typical, tuple(ordered)))
                    continue
                confidence = pool[shift] / sum(pool.values())
                yield Candidate(replace(r.timing, tail=key), estimate,
                                9 - 6 * confidence, "exit_support_probe",
                                (r.source, shift, typical, tuple(ordered)))


def _rectangles(goal, player, rows):
    """Complete a missing S/H pair using three independent clean positions."""
    groups = defaultdict(lambda: defaultdict(list))
    kb = keyboard(player)
    for r in rows:
        t = r.timing
        if t.neutral()!=t:
            continue
        # Same F1 phase preserves the switch-animation branch at a given y.
        shared = (t.f1 % 8,t.op,t.mode,t.begin,t.end,t.story,t.letter,t.extra,r.home)
        groups[shared][t.f1,t.f1+t.f2].append(r)
    for cells in groups.values():
        solid = {key:v[0] for key,v in cells.items() if len({r.actual for r in v})==1}
        starts = defaultdict(list)
        ends = defaultdict(list)
        for x,y in solid:
            starts[x].append(y)
            ends[y].append(x)
        estimates = defaultdict(dict)
        for (a,b),corner in solid.items():
            for x in ends[b]:
                for y in starts[a]:
                    if (x,y) in cells or x==a or y==b:
                        continue
                    left,right=solid[x,b],solid[a,y]
                    opt=replace(left.timing,f2=y-x)
                    if y-x < kb.minimum(opt.letter,opt.extra) or y-x>1600:
                        continue
                    val=(left.actual+right.actual-corner.actual)%65536
                    estimates[opt][val]=(left.source,right.source,corner.source)
        for opt,possibilities in estimates.items():
            if len(possibilities)==1:
                value,proof=next(iter(possibilities.items()))
                if abs(signed(value-goal))<=8:
                    yield Candidate(opt,value,2+abs(signed(value-goal))*2,"paired_endpoints",proof)


def _measured_probe(t, player, model, goal, value, quality):
    """Explore another pair of measured endpoints after local controls stall.

    Both table phases must have direct support. A pooled control is a proposal
    only. Preserve the support counts, including all conflicting outcomes.
    """
    pos = tail_key(t.f1, t.f2)
    exact_phase = bool(model.phase.get(pos))
    if t.f1 not in model.ms or t.extra or (not exact_phase and pos[1] not in model.mh):
        return
    shift = signed(goal-value)
    for side in ("tail", "head"):
        for tap in TAPS:
            measured, why = model.effect(t.f1, t.f2, side, tap, allow_prior=False)
            pool = model.pool.get((side, tap) if side == "head" else (side, tap, 0))
            if not pool or (measured is not None and measured != shift):
                continue
            votes, count = pool[shift], sum(pool.values())
            if not votes or (measured is None and (votes < 3 or votes*2 < count)):
                continue
            opt = replace(t, **{side:tap})
            broad = not exact_phase and (votes != count or votes < 5)
            # A weaker, unconditioned exit can serve as a secondary probe
            # only for a single-cycle gap with a unique, repeated adjustment.
            if broad and (abs(shift) != 1 or model.effect(t.f1,t.f2,side,tap)[0] != shift
                          or votes < 3 or votes * 2 < count):
                continue
            mixed = len(model.phase.get(pos, ())) > 1
            cost = 4 + quality + 3*(1-votes/count) + mixed + (measured is None) + (not exact_phase)
            yield Candidate(opt, goal, cost + 3*broad,
                            "pooled_single_probe" if broad else "measured_endpoint_probe",
                            (value, shift, side, tap, votes, count, why, mixed, exact_phase))


def _neighbor(goal, player, row, model):
    t = row.timing
    if abs(signed(row.actual - goal)) < 250:
        return
    tests = []
    for dx, dn in product((-1, 0, 1), repeat=2):
        try:
            projected = model.estimate(player, replace(t, f1=t.f1 + dx, f2=t.f2 + dn))
        except (KeyError, ValueError):
            continue
        tests.append((abs(signed(row.actual - projected.value)), dx, dn, projected.value))
    if len(tests) < 2:
        return
    tests.sort()
    gap, dx, dn, value = tests[0]
    if gap > 100 or tests[1][0] - gap < 100 or (dx, dn) == (0, 0):
        return
    if not consistent_clock(row, model, dx, dn):
        return
    try:
        base = model.estimate(player, t)
    except (KeyError, ValueError):
        return
    for step in (7, 4):
        alt = replace(t, begin=t.begin - dx*step, end=t.end - dn*step)
        if abs(alt.begin) <= 10 and abs(alt.end) <= 8:
            yield Candidate(alt, base.value, 4 if step == 7 else 8,
                            "adjacent_hypothesis", (row.source, dx, dn, value, gap))


def _realign_title(goal, player, rows, model):
    """A coarse move closed a large gap but did not reach the tap range.

    Test the earlier title clock once, preserving the revised naming route.
    This is a probe, not an estimate of the console seed.
    """
    if player.reference or len(rows) < 2:
        return
    previous, last = rows[-2:]
    gap = abs(signed(last.actual-goal))
    if (last.timing.op != 32371 or previous.home != last.home
            or not 32 < gap <= 1024 or abs(signed(previous.actual-goal)) < 4096):
        return
    # For a less decisive recovery require two clean, distinct earlier
    # scripts on the same title button, device, identity and HOME timing.
    anchors = {r.timing:r.source for r in rows[:-2]
               if r.player == last.player and r.home == last.home
               and r.timing.op == 32363 and r.timing.mode == last.timing.mode
               and abs(signed(r.actual-goal)) <= 10}
    if gap > 250 and len(anchors) < 2:
        return
    for c in _neighbor(goal, player, previous, model):
        if c.timing != last.timing or abs(c.error(goal)) > 15:
            continue
        proof = (previous.source, last.source, gap, -8)
        if gap > 250:
            proof += (tuple(anchors.values()),)
        yield Candidate(replace(last.timing, op=32363), c.predicted, 2,
                        "title_after_recovery_probe", proof)


def _neutral_title_probe(goal, player, rows, model):
    """Test a new title without a tap before borrowing another tap's effect.

    Only remove a supplement supported by repeated, unanimous controls.
    The prospective estimate is for the neutral card, never the untried pair.
    """
    if not rows or player.reference:
        return
    row = rows[-1]
    t = row.timing
    if (not 10 <= abs(signed(row.actual-goal)) <= 32 or t.head != BASE
            or t.tail == BASE or t.width):
        return
    counts = model.pool.get(("tail", t.tail, 0))
    if not counts or len(counts) != 1 or sum(counts.values()) < 5:
        return
    removal, = counts
    old, _ = model.effect(t.f1, t.f2, "tail", t.tail, 0)
    if old != removal:
        return
    for mode, seed in t.title_seeds(player).items():
        if mode == t.mode or seed is None:
            continue
        try:
            delta = (seed_delta(t.f1, seed, player.gender, player.k)
                     - seed_delta(t.f1, t.title_seeds(player)[t.mode], player.gender, player.k))
        except ValueError:
            continue
        estimate = (row.actual + delta - removal) % 65536
        gap = signed(goal-estimate)
        if abs(gap) > 9 or abs(gap) >= abs(signed(goal-row.actual)):
            continue
        possible = []
        for tap in TAPS:
            pool = model.pool.get(("head", tap))
            shift, _ = model.effect(t.f1, t.f2, "head", tap)
            if pool and gap == shift and pool[gap] >= 3 and pool[gap]*2 >= sum(pool.values()):
                possible.append(tap)
        if possible or gap == 0:
            yield Candidate(replace(t.neutral(), mode=mode), estimate, 4,
                            "neutral_title_probe",
                            (row.source, delta, -removal, sum(counts.values()), tuple(possible)))


def _retry_neutral_clock(goal, player, rows, model):
    """An unrecognised gross miss cannot teach an endpoint adjustment.

    Recover the earlier neutral plan from the preceding cards, not from a
    target-specific receipt or an inferred host-to-console phase.
    """
    if len(rows) < 2 or player.reference:
        return
    last = rows[-1]
    if (last.timing.op == 32363 and len(rows) >= 3 and rows[-2].timing.op == 32371
            and rows[-2].home == last.home
            and abs(signed(last.actual-goal)) >= 4096
            and abs(signed(last.actual-rows[-2].actual)) >= 4096):
        # The two titles produced distinct gross misses. Test a midpoint of
        # the host deadlines once, without interpreting ID order as time.
        for probe in _retry_neutral_clock(goal, player, rows[:-1], model):
            if probe.timing == last.timing:
                yield Candidate(replace(last.timing, op=32367), probe.predicted, 2,
                                "neutral_clock_midpoint", (rows[-2].source,last.source,32371,32363))
        return
    if (last.timing.op != 32371 or abs(signed(last.actual-goal)) < 4096
            or rows[-2].home != last.home or last.timing != last.timing.neutral()):
        return
    if any(_neighbor(goal, player, last, model)):
        return
    for probe in _neutral_title_probe(goal, player, rows[:-1], model):
        if probe.timing == last.timing:
            yield Candidate(replace(probe.timing, op=32363), probe.predicted, 2,
                            "neutral_clock_probe", (rows[-2].source, last.source, -8))


def _title_alignment(goal, player, rows, model):
    """Preserve a neutral frame pair when its model and card disagree.

    A large gap is not a signed delay. Test the other title deadline once
    if there is no clear neighbouring-frame match. A later card should
    not silently erase an unresolved pair.
    """
    if player.reference:
        return
    for row in reversed(rows):
        t = row.timing
        if (t.op != 32371 or t.begin or t.end or t.story
                or t != t.neutral() or abs(signed(row.actual-goal)) <= 250):
            continue
        if any(r.timing == t and abs(signed(r.actual-goal)) <= 32 for r in rows):
            continue
        try:
            nominal = model.estimate(player, t)
        except (KeyError, ValueError):
            continue
        # An extra page turn can mimic the size of an adjacent-frame
        # miss. For an exact neutral forecast keep the entire keyboard
        # path intact and probe the other title clock once. Neither the
        # card nor the estimate identifies which edge moved.
        if t.extra:
            if nominal.value != goal:
                continue
        elif abs(signed(nominal.value-goal)) > 12 or any(_neighbor(goal,player,row,model)):
            continue
        yield Candidate(replace(t,op=32363), nominal.value, 8,
                        "title_alignment_probe", (row.source,))


def search(goal, player, history=(), *, limit=6, model=None, indexed=True, easycon=False):
    target = number(goal)
    if easycon and (player.reference or player.device != "ns1-fr-en"):
        raise ValueError("仅支持 NS1 英文火红有档母版")
    # bases() already enforces the per-name, letter and page budget.
    # Exclude values below the template's own floor before truncating the
    # ranking. Never clamp the requested F2, as that changes the prediction.
    floor = EN_SAVED_F2_MIN if easycon else 0
    if not 1 <= limit <= 100:
        raise ValueError("invalid candidate count")
    model = model or public_model()
    rows = [r for r in history if r.player == player]
    if len({r.source for r in rows}) != len(rows):
        raise ValueError("duplicate card receipt")
    table = _paths(player, model) if indexed and model is public_model() else None
    if table and not rows:
        initial = _initial(table, target, model, limit, floor)
        if initial is not None:
            for c in initial:
                c.timing.validate(player)
            return initial
        table = None
    seen = Counter(r.timing for r in rows)
    learned = effect_table(rows)
    candidates = {}

    def offer(c):
        if easycon and c.timing.f2 < keyboard(player).saved_minimum(c.timing.letter, c.timing.extra):
            return
        if c.timing in seen and c.origin not in ("previous_card", "repeat_for_alignment", "isolated_interval_recheck",
                                                "menu_clock_recheck", "exit_clock_recheck"):
            return
        previous = candidates.get(c.timing)
        if previous is None or rank(c,target) < rank(previous,target):
            candidates[c.timing] = c

    for c in _on_card(target, player, rows, model, learned):
        offer(c)
    for c in _rectangles(target, player, rows):
        offer(c)
    if rows:
        if not player.reference:
            for c in isolated_retry(target, rows, model):
                offer(c)
            for c in corrections(target, rows, model):
                offer(c)
            for c in delay_probe(target, rows, model):
                offer(c)
            for c in delay_alignment(target, rows, model):
                offer(c)
            for c in fine_probe(target, rows, model):
                offer(c)
            for c in open_key_probe(target, rows, model):
                offer(c)
            for c in _exit_probe(target, player, rows, model, learned):
                offer(c)
            for stream in (coarse(rows[-1],target,model,rows[:-1]), menu_trials(rows,target,model),
                           boxes(rows,target), transfers(rows,target), corrected_siblings(rows,target,model),
                           _realign_title(target,player,rows,model), _neutral_title_probe(target,player,rows,model),
                           _retry_neutral_clock(target,player,rows,model)):
                for c in stream:
                    offer(c)
        if abs(signed(rows[-1].actual-target))>=4096:
            for c in _neighbor(target, player, rows[-1], model):
                offer(c)
        if not any(c.origin=="adjacent_hypothesis" for c in candidates.values()):
            for c in _title_alignment(target,player,rows,model):
                offer(c)
    closest = []
    tried = {(r.timing.f1, r.timing.f2) for r in rows}
    explore = not player.reference and len(rows) >= 4
    # Do not keep adding borrowed controls to a stale miss while an exact
    # untested neutral prediction is available at a new pair of endpoints.
    stalled = (explore and len(tried) >= 2 and
               not any(not c.error(target) for c in candidates.values()))
    static = _static_effects(model) if table else None
    home = rows[-1].home if rows else 0
    local = {(pos,side) for who,pos,side,_,h in learned if who==player and h==home}
    for x, n, letter, mode, extra, raw, quality in (table.near(target) if table else bases(player, model)):
        if n < floor:
            continue
        distance = abs(signed(raw - target))
        if distance > 36:
            if len(closest) < limit or distance < closest[-1][0]:
                closest.append((distance, x, n, letter, mode, extra, raw, quality))
                closest.sort()
                del closest[limit:]
            continue
        t = Timing(x, n, letter, mode, extra)
        if explore and (x,n) not in tried and 0 < distance <= 16:
            for c in _measured_probe(t, player, model, target, raw, quality):
                offer(c)
        cost = (12 + quality + (mode != "long") * 2 + extra * 1.25
                + (t.letter != keyboard(player).first) * 0.25)
        if stalled and not distance and (x, n) not in tried:
            offer(Candidate(t, raw, 7 + (cost-12)/2, "fresh_neutral_probe",
                            (len(rows), len(tried), quality)))
        if (static and x not in static[0] and tail_key(x,n) not in static[1]
                and not (local and ((position(t,"head"),"head") in local
                                   or (position(t,"tail"),"tail") in local))):
            offer(Candidate(t, raw, cost+distance*3, "table", (raw,0,("none","none"))))
            continue
        for opt, shift, risk, evidence in _controls(t, player, model, learned, home, False):
            value = (raw + shift) % 65536
            residual = abs(signed(value - target))
            if residual > distance and (opt != t):
                continue
            offer(Candidate(opt, value, cost + risk + residual*3,
                            "table" if opt == t else "table_contrast", (raw, shift, evidence)))
    for delta, x, n, l, mode, extra, value, quality in closest:
        offer(Candidate(Timing(x, n, l, mode, extra), value, 20 + quality + delta*3, "nearest_probe"))
    result = sorted(candidates.values(), key=lambda c: rank(c, target))[:limit]
    if table and (len(result) < limit or rank(result[-1],target)[0] >= 131):
        return search(target, player, rows, limit=limit, model=model, indexed=False, easycon=easycon)
    if not result:
        raise ValueError("无新的可执行参数，保留现有记录")
    for c in result:
        c.timing.validate(player)
    return result
