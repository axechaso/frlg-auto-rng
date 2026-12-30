"""Offline, card-only phase check for the calibrated English Switch route.

Keep the new-game menu independent of the title. A whole-dialogue shift
can change the default name draw without changing either F1 or F2.
"""

from collections import Counter
from dataclasses import asdict, dataclass
from functools import lru_cache

from .model import public_model, seed_delta
from .timing import keyboard, signed
from .title_seeds import local_seed


@dataclass(frozen=True)
class Match:
    title: int
    menu: int
    entry: int
    confirm: int
    interval: int
    conditional_seed: str
    predicted: str
    residual: int
    effects: tuple

    @property
    def rank(self):
        # Prefer small common shifts over several independent slips.
        motion = (
            abs(self.title)
            + abs(self.menu - self.title)
            + abs(self.entry - self.menu)
            + abs(self.interval)
        )
        return motion, abs(self.residual), abs(self.entry) + abs(self.confirm)


@lru_cache(maxsize=512)
def _origins(player, mode, delay, x, radius):
    """Per-title hypotheses, including a possible shift in the title-to-menu gap."""
    origins = []
    for j in range(-radius, radius + 1):
        seed = local_seed(mode, 1835 + delay + j)
        if seed is None:
            continue
        for menu in range(-radius, radius + 1):
            try:
                delta = seed_delta(x, seed, player.gender, player.k + menu - j)
            except ValueError:
                continue
            origins.append((j, menu, seed, delta))
    return tuple(origins)


def matches(row, *, radius=1, tolerance=16, model=None):
    """Enumerate phase combinations within a signed, wrapping TID residual.

    All event offsets are relative to the issued OP aim. F1 changes by entry-menu.
    The last A changes the interval by confirm-entry. The keyboard route,
    including the relative first letter, is held fixed in this diagnostic.
    """
    if type(radius) is not int or not 0 <= radius <= 4:
        raise ValueError("偏帧范围应为 0 到 4")
    if type(tolerance) is not int or not 0 <= tolerance <= 480:
        raise ValueError("卡号允许误差应为 0 到 480")
    p, t = row.player, row.timing
    if p.reference or p.device != "ns1-fr-en":
        raise ValueError("偏帧检查仅支持 NS1 英文火红")
    model = model or public_model()
    kb = keyboard(p)
    out = []
    for u in range(-2 * radius, 2 * radius + 1):
        x = t.f1 + u
        if x not in model.s:
            continue
        origins = _origins(p, t.mode, t.title_delay + t.title_aim, x, radius)
        for w in range(-2 * radius, 2 * radius + 1):
            n = t.f2 + w
            if not kb.minimum(t.letter, t.extra) <= n <= 1600:
                continue
            try:
                base = model.base(
                    x, n, 0x2CD5, "male", 1240, kb.pages + t.extra, t.letter, extended=True
                )
            except (KeyError, ValueError):
                continue
            # With no measured effect, report the uncorrected baseline
            # explicitly. Such a candidate cannot establish a title bias.
            head, left = model.effect(x, n, "head", t.head)
            tail, right = model.effect(x, n, "tail", t.tail, t.width)
            adjustment = (head or 0) + (tail or 0)
            for j, menu, seed, delta in origins:
                entry = menu + u
                confirm = entry + w
                if max(abs(entry), abs(confirm)) > radius:
                    continue
                value = (base.value + delta + adjustment) % 65536
                residual = signed(value - row.actual)
                if abs(residual) <= tolerance:
                    out.append(
                        Match(
                            j,
                            menu,
                            entry,
                            confirm,
                            w,
                            f"{seed:04X}",
                            f"{value:05d}",
                            residual,
                            (left, right),
                        )
                    )
    return sorted(out, key=lambda m: m.rank)


def _only(values):
    values = set(values)
    return next(iter(values)) if len(values) == 1 else None


def inspect_cards(rows, *, radius=1, tolerance=16, limit=6, model=None):
    """Separate axes and retain ambiguity. Equal source IDs cannot vote twice."""
    rows = tuple(rows)
    if not rows or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("请提供有效读卡记录及 1 到 100 的显示条数")
    if len({r.source for r in rows}) != len(rows) or len({r.player for r in rows}) != 1:
        raise ValueError("请使用同一身份且来源不重复的读卡记录")
    cards = []
    votes = Counter()
    compatible = []
    last = rows[-1]
    for row in rows:
        found = matches(row, radius=radius, tolerance=tolerance, model=model)
        title = _only(m.title for m in found)
        t, ref = row.timing, last.timing
        # Only a single title offset shared by ALL in-range explanations
        # votes. An empty set, or a tie hidden by limit, cannot cast a vote.
        if (
            found
            and row.home
            and row.home == last.home
            and (t.op, t.mode, t.story) == (ref.op, ref.mode, ref.story)
        ):
            compatible.append({m.title for m in found})
            if title is not None and all("unknown" not in m.effects for m in found):
                votes[title] += 1
        cards.append(
            {
                "source": row.source,
                "actual": f"{row.actual:05d}",
                "count": len(found),
                "assumed_title_shift": t.title_aim,
                "title": title,
                "f1": _only(m.entry - m.menu for m in found),
                "f2": _only(m.interval for m in found),
                "candidates": [asdict(m) for m in found[:limit]],
            }
        )
    common = _only(votes) if sum(votes.values()) >= 2 else None
    if any(common not in titles for titles in compatible):
        common = None
    return {
        "scope": "conditional_only",
        "observed_seed": None,
        "radius": radius,
        "tolerance": tolerance,
        "title_votes": dict(votes),
        "common_title": common,
        "cards": cards,
    }
