"""Frame coordinates are nominal GBA VBs. Host deadlines are milliseconds."""
from dataclasses import dataclass, replace
from functools import lru_cache
from types import MappingProxyType

from .title_seeds import LOCAL_KEYS, local_seed

# The baseline and delayed local titles use separate first-pass table
# rows. The reference console's seed identifiers stay in its own scope.
LOCAL = MappingProxyType({key: local_seed(key, 1835) for key in LOCAL_KEYS})
REFERENCE = {"long": 0x2CD5, "short": 0x2CCC, "start": 0x2CCD,
             "late105": 0xBFD7, "late210": 0x24F7}
TITLE = {"long": ("A", 2100), "short": ("A", 1500), "start": ("PLUS", 3000)}
BASE = "-"
# Physical controller events only. CPLUS rows in the source are retained
# for audit and not translated into an unverified input.
TAPS = {"22/START/4": (367, "PLUS", 67), "23/START/3": (383, "PLUS", 50),
        "24/START/3": (400, "PLUS", 50), "24/A/2": (400, "A", 33),
        "21/START/3": (350, "PLUS", 50)}
WIDTHS = {0: 50, 1: 67, 2: 83, 5: 133, 6: 150, 23: 433}
ENTRY_HOLDS = {"hold4": 67, "hold23": 383, "hold24": 400, "hold25": 417}

# The English NS1 saved-game template checks the fixed wait in 120 Hz
# counters before sending any input. Round up there, then convert to VBs.
EN_SAVED_F2_MS = 4250
EN_SAVED_F2_TICKS = (EN_SAVED_F2_MS * 750009 + 6249999) // 6250000
EN_SAVED_F2_MIN = (EN_SAVED_F2_TICKS + 1) // 2


def number(value):
    if type(value) is int and 0 <= value <= 65535:
        return value
    if isinstance(value, str) and 1 <= len(value) <= 5 and value.isascii() and value.isdecimal():
        return number(int(value))
    raise ValueError("TID 必须在 00000 到 65535 范围内")


def signed(d):
    return (d + 32768) % 65536 - 32768


def page_jump(n, pages):
    return 1972 if (n - 3 - 2 * pages) % 8 == 0 else 0


def ms(frame):
    return round(frame * 1000 / 60)


def _codes():
    result = {}
    for p, grid in enumerate((("ABCDEF_.", "GHIJKL", "MNOPQRS", "TUVWXYZ "),
                              ("abcdef", "ghijkl", "mnopqrs", "tuvwxyz"),
                              ("01234", "56789", "!?♂♀/-", "…“”‘’")), 1):
        for y, row in enumerate(grid, 1):
            for x, ch in enumerate(row, 1):
                if ch != "_":
                    result[ch] = (p, x, y)
    return result


CODES = _codes()


@dataclass(frozen=True)
class Player:
    name: str
    gender: str
    device: str = "ns1-fr-en"
    reference: bool = False

    def __post_init__(self):
        if (self.gender not in ("female", "male") or not isinstance(self.name, str)
                or not 1 <= len(self.name) <= 7 or not self.name.strip()
                or not all(ch in CODES for ch in self.name)):
            raise ValueError("请输入英文键盘可用的 1–7 个字符并选择性别")
        if not isinstance(self.device, str) or not self.device.strip() or type(self.reference) is not bool:
            raise ValueError("missing calibration scope")
        if self.reference and (self.name, self.gender) != ("A", "male"):
            raise ValueError("公开协测数据限定男 A")

    @property
    def seeds(self):
        return REFERENCE if self.reference else LOCAL

    @property
    def k(self):
        return 1240 if self.reference else 1239


@dataclass(frozen=True)
class Keyboard:
    first: int
    after: int
    pages: int

    def ok(self, letter):
        # Keep short names compatible with the measured F1+130 exit.
        return max(130, letter + self.after)

    def minimum(self, letter, extra=0):
        return max(180, self.ok(letter) + extra * 40 + 50)

    def saved_minimum(self, letter, extra=0):
        """First legal F2 for this exact input path in the NS1 English template."""
        return max(EN_SAVED_F2_MIN, self.minimum(letter, extra))


@lru_cache(maxsize=256)
def keyboard(player):
    """Compute only the time budget. Emission rebuilds the signed template path."""
    pg = x = y = 1
    frames = turns = 0
    for i, key in enumerate(player.name):
        page, col, row = CODES[key]
        while pg != page:
            pg = pg % 3 + 1
            turns += 1
            frames += 39
            if pg == 3:
                x = min(x, 6)
        frames += 6 * (abs(x - col) + abs(y - row))
        if i == 0:
            first = frames
        x, y = col, row
        frames += 6
    return Keyboard(max(90, first + 73), frames - first, turns)


@dataclass(frozen=True)
class Timing:
    f1: int
    f2: int
    letter: int
    mode: str = "long"
    extra: int = 0
    head: str = BASE
    tail: str = BASE
    width: int = 0
    op: int = 32371
    begin: int = 0
    end: int = 0
    # Whole new-game/dialogue block only. Title and naming have their own deadlines.
    story: int = 0

    @property
    def title_delay(self):
        """Only whole 105-frame shifts, each with its own bounded host trim."""
        if type(self.op) is int:
            for frames in (0, 105, 210):
                if 32330 <= self.op - ms(frames) <= 32460:
                    return frames
        raise ValueError("unsupported OP window")

    @property
    def title_aim(self):
        """Nearest whole frame within the selected OP window, never an observation."""
        return round((self.op - 32371 - ms(self.title_delay)) * 60 / 1000)

    def title_seeds(self, player):
        if not self.title_delay:
            return player.seeds
        if player.device != "ns1-fr-en" or player.reference:
            raise ValueError("unverified delayed title route")
        return {k: local_seed(k, 1835+self.title_delay) for k in LOCAL_KEYS}

    def op_fields(self):
        target = 3888 + 2*self.title_delay
        fixed = (30600*750009 + 6249999)//6250000
        return target, self.op - (30600 + (target-fixed)*6250000//750009)

    def validate(self, player):
        kb = keyboard(player)
        if (not all(type(n) is int for n in (self.f1, self.f2, self.letter, self.extra, self.width,
                                             self.op, self.begin, self.end))
                or not 2673 <= self.f1 <= 2973 or not 0 <= self.extra <= 3
                or not kb.first <= self.letter <= kb.first + 8
                or not kb.minimum(self.letter, self.extra) <= self.f2 <= 1600
                or self.head not in (BASE, "openB", *TAPS, *ENTRY_HOLDS) or self.tail not in (BASE, *TAPS)
                or (self.head == "openB" and (player.reference or player.device != "ns1-fr-en"))
                or self.width not in WIDTHS or self.width and self.tail != BASE
                or self.mode not in self.title_seeds(player) or self.title_seeds(player)[self.mode] is None
                or abs(self.begin) > 10 or abs(self.end) > 8
                or type(self.story) is not int or self.story not in (-6, -3, 0, 3, 6)
                or (player.reference and self.story)):
            raise ValueError("时序、姓名或按键范围无效")

    def neutral(self):
        return replace(self, head=BASE, tail=BASE, width=0)


@dataclass(frozen=True)
class Reading:
    player: Player
    timing: Timing
    actual: int
    source: str
    home: int = 0

    def __post_init__(self):
        self.timing.validate(self.player)
        if type(self.actual) is not int or not self.source:
            raise ValueError("missing card or origin")
        number(self.actual)
