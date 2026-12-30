"""Deterministic route conversion from frames to controller deadlines."""
import itertools
from dataclasses import asdict
from typing import NamedTuple

from .model import public_model
from .timing import BASE, CODES, ENTRY_HOLDS, TAPS, TITLE, WIDTHS, keyboard, ms, number


class WindowEvidence(NamedTuple):
    method: str
    sources: tuple
    baseline: int
    delta: int
    aim: int
    seed: str
    adjustment: int = 0
    # Score weights and public-table provenance. No measured game seed.
    support: tuple = ()
    scope: str = "conditional_only"


def navigation(name):
    """Reference navigation for time budgets and offline parity tests."""
    page = col = row = 1
    events = []
    at = 0
    for c in name:
        target, x, y = CODES[c]
        while page != target:
            events.append([at, "Y", 50])
            at += 650
            page = page % 3 + 1
            if page == 3:
                col = min(col, 6)
        for count, positive, negative in [(x-col, "LS RIGHT", "LS LEFT"), (y-row, "LS DOWN", "LS UP")]:
            for _ in range(abs(count)):
                events.append([at, positive if count > 0 else negative, 50])
                at += 100
        col, row = x, y
        events.append([at, "A", 50])
        at += 100
    events.append([at, "X", 50])
    return events


def keys(player, t):
    if player.reference:
        raise ValueError("协测数据只供回放，禁止以协测标题参数生成本机按键")
    t.validate(player)
    kb = keyboard(player)
    x = t.f1 - 2673

    def rel(frame):
        return ms(x + frame) - ms(x)

    left = [[0, "B" if t.head == "openB" else "A", ENTRY_HOLDS.get(t.head,50)]]
    if t.head in TAPS:
        left.append(list(TAPS[t.head]))
    path = navigation(player.name)
    offset = rel(t.letter) - next(at for at, k, _ in path if k == "A")
    nav = [[offset + at, {"Y": "MINUS", "X": "PLUS"}.get(key, key), w] for at, key, w in path]
    ok = kb.ok(t.letter)
    nav[-1][0] = rel(ok)
    nav.extend([rel(ok + 40*i), "MINUS", 50] for i in range(1, t.extra + 1))
    right = [[rel(t.f2), "A", WIDTHS[t.width]]]
    if t.tail != BASE:
        at, k, w = TAPS[t.tail]
        right.append([rel(t.f2)+at, k, w])
    physical = left + nav + [[at+t.end, k, w] for at, k, w in right]
    if (nav[0][0] < 1200 or nav[-1][0] + 800 > right[0][0] + t.end or
            any(a[0]+a[2] >= b[0] for a, b in itertools.pairwise(physical))):
        raise ValueError("姓名与末键间隔不足")
    return left, nav, right


def describe(player, goal, candidate):
    t = candidate.timing
    target = number(goal)
    seed = t.title_seeds(player)[t.mode]
    window = isinstance(candidate.evidence, WindowEvidence)
    if candidate.origin == "phase_probe" or window:
        seed = int(candidate.evidence.seed, 16)
    try:
        base = public_model().base(t.f1, t.f2, seed, player.gender, player.k,
                                   keyboard(player).pages + t.extra, t.letter,
                                   extended=not player.reference)
    except (ValueError, KeyError):
        # A real local receipt may outlive the published window. It remains
        # a valid observation but does not create a new model endpoint.
        if candidate.origin in {"table", "table_contrast", "nearest_probe"}:
            raise
        base = None
    data = {
        "target": f"{target:05d}",
        "name": player.name,
        "gender": player.gender,
        "device": player.device,
        "timing": asdict(t),
        "conditional_seed": f"{seed:04X}",
        "observed_seed": None,
        "title_delay_frames": t.title_delay,
        "k": player.k,
        "base": base.value if base else None,
        "base_sources": base.components if base else (),
        "estimated": f"{candidate.predicted:05d}",
        "estimated_error": candidate.error(target),
        "origin": candidate.origin,
        "evidence": candidate.evidence,
        "verified_run": False,
    }
    if candidate.origin == "phase_probe" or window:
        data["nominal_seed"] = f"{t.title_seeds(player)[t.mode]:04X}"
        data["assumed_title_shift"] = candidate.evidence.aim
        data["evidence"] = candidate.evidence._asdict()
    if window:
        data["base"] = candidate.evidence.baseline
        data["base_sources"] = (candidate.evidence.method,)
    if not player.reference:
        left, nav, right = keys(player, t)
        op_target, op_trim = t.op_fields()
        data.update(title=[t.op, *TITLE[t.mode]], menu_after_title_ms=6767+t.story,
                    op_target_frame=op_target, op_correction_ms=op_trim,
                    guide_after_title_ms=7767+t.story, name_after_title_ms=ms(t.f1+886)+t.begin,
                    entry=left, navigation=nav, exit=[[at+t.end, k, w] for at,k,w in right],
                    select_frames=[round(at*.06) for at,k,w in nav if k=="MINUS"],
                    easycon_frames=[t.f1*2, t.f2*2])
    return data
