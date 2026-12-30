"""Public S/H, seed draw delta, matched input contrasts. No run-time network."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
from pathlib import Path

from .default_name import sample
from .timing import BASE, TAPS, keyboard, page_jump, signed

PINS = {
    "curves": "4c9294ac1992d8bc48333e140dab669ed62f3d02b4d1d5a8ac5ec3e6a311a067",
    "cohort": "0d6af5a3ad541c25015aabc310e92f800046c658ae4b8b6398943286ab4d533d",
}


def snapshot(key):
    raw = Path(__file__).with_name(key + ".json").read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != PINS[key]:
        raise ValueError("研究表已变化，请重新核对来源和验证结果")
    return json.loads(raw)


@lru_cache(maxsize=24576)
def seed_delta(x, seed, gender, k):
    return sample(0x2CD5, x, "male", 1240).cost - sample(seed, x, gender, k).cost


def unique_mode(counts):
    common = counts.most_common(2)
    if common and (len(common) == 1 or common[0][1] > common[1][1]):
        return common[0][0]
    return None


def tail_key(x, n):
    return x % 8, x + n


@dataclass(frozen=True)
class Estimate:
    value: int
    quality: int
    components: tuple


class Model:
    def __init__(self, data):
        self.s, self.h, self.ms, self.mh = (
            {int(x): y for x, y in data[name].items()}
            for name in ("S", "H", "measured_S", "measured_H"))
        self.records = tuple(map(tuple, data["records"]))
        self.head = defaultdict(Counter)
        self.tail = defaultdict(Counter)
        self.phase = defaultdict(Counter)
        self.letters = defaultdict(Counter)
        self.pool = defaultdict(Counter)
        self._measure()

    def _measure(self):
        # Never compare two differing L, page, opposite supplement or width.
        index = {r[:-1]: r[-1] for r in self.records}
        for x, n, letter, hold, a, b, value in self.records:
            pos = tail_key(x, n)
            if not hold and a == b == BASE and x in self.ms:
                v = signed(value - 18752 * n + self.ms[x] - page_jump(n, 0))
                self.phase[pos][v] += 1
                self.letters[pos, letter][v] += 1
            if a in TAPS:
                base = index.get((x, n, letter, hold, BASE, b))
                if base is not None:
                    delta = signed(value - base)
                    self.head[x, a][delta] += 1
                    self.pool["head", a][delta] += 1
            if b in TAPS or hold:
                base = index.get((x, n, letter, 0, a, BASE))
                if base is not None:
                    delta = signed(value - base)
                    self.tail[pos, b, hold][delta] += 1
                    self.pool["tail", b, hold][delta] += 1

    def base(self, x, n, seed, gender, k, pages, letter, *, curve_only=False, extended=False):
        y = x + n
        score = 0
        components = []
        if not curve_only and x in self.ms:
            s = self.ms[x]
            components.append("S_table")
        else:
            s = self.s[x]
            components.append("S_curve")
            score += 3
        h = None
        if not curve_only:
            pos = tail_key(x, n)
            h = unique_mode(self.letters.get((pos, letter), Counter()))
            if h is not None:
                components.append("H_phase_L")
            else:
                h = unique_mode(self.phase.get(pos, Counter()))
                if h is not None:
                    components.append("H_phase")
                    score += 1
            if h is None and y in self.mh:
                h = self.mh[y]
                components.append("H_pooled")
                score += 2
        if h is None:
            if extended and y in EXTRA:
                h = EXTRA[y]
                components.append("H_other_usb")
                score += 14
            else:
                h = self.h[y]
                components.append("H_curve")
                score += 4
        delta = seed_delta(x, seed, gender, k)
        jump = page_jump(n, pages)
        if jump:
            score += 2
        return Estimate((18752 * n + h - s + delta + jump) % 65536,
                        score, (*components, delta, jump))

    def effect(self, x, n, side, action, width=0, *, allow_prior=True):
        if action == BASE and not width:
            return 0, "none"
        if side == "head":
            counts = self.head.get((x, action))
            pooled = self.pool.get((side, action))
        else:
            counts = self.tail.get((tail_key(x, n), action, width))
            pooled = self.pool.get((side, action, width))
        if counts and len(counts) == 1:
            return next(iter(counts)), "paired_public"
        if allow_prior and pooled:
            mode = unique_mode(pooled)
            if mode is not None:
                return mode, "pooled_probe"
        return None, "unknown"

    def estimate(self, player, t, *, curve_only=False, allow_prior=True):
        base = self.base(t.f1, t.f2, t.title_seeds(player)[t.mode], player.gender, player.k,
                         keyboard(player).pages + t.extra, t.letter,
                         curve_only=curve_only, extended=not player.reference and not curve_only)
        h, h_source = self.effect(t.f1, t.f2, "head", t.head, allow_prior=allow_prior)
        v, v_source = self.effect(t.f1, t.f2, "tail", t.tail, t.width, allow_prior=allow_prior)
        if h is None or v is None:
            raise ValueError("缺少该按法的可用差值")
        score = base.quality + sum({"none": 0, "paired_public": 2, "pooled_probe": 7}[a]
                                   for a in (h_source, v_source))
        return Estimate((base.value + h + v) % 65536, score, (*base.components, h, h_source, v, v_source))


# Long names may outlast the published range. Relative H from local offline
# English FR USB records (TID + S - 18752*n - conditional jump). Different
# hardware path: these are explicitly lower-priority approximate probes.
# F3, CA12, CA06, respectively. No extrapolation at intermediate frames.
EXTRA = {3845: -11473, 4120: 9272, 4174: -2931}


@lru_cache(maxsize=1)
def public_model():
    return Model(snapshot("curves"))
