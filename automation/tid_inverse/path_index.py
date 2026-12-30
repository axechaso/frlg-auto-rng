"""Bounded in-memory posting lists for the immutable public timing surface.

No card results, inferred offsets or device state enter this index. Store each
path once even though 73 neighbouring targets may need its controls.
"""
from array import array


class PathIndex:
    def __init__(self, rows, modes, first, effects):
        self.modes = tuple(modes)
        self.first = first
        ids = {mode: i for i, mode in enumerate(self.modes)}
        buckets = [None]*65536
        heads, tails = effects
        self.special = {}
        for seq, (x,n,letter,mode,extra,value,quality) in enumerate(rows):
            if (not 0 <= x-2673 < 512 or not 0 <= n < 2048 or not 0 <= letter-first < 16
                    or not 0 <= extra < 4 or not 0 <= quality < 256 or seq >= 1<<27
                    or ids[mode] >= 8 or not 0 <= value < 65536):
                raise ValueError("timing path cannot be represented losslessly")
            # Sorting these words restores the exact enumeration order, including ties.
            code = (seq<<37 | (x-2673)<<28 | n<<17 | (letter-first)<<13 |
                    ids[mode]<<10 | extra<<8 | quality)
            if buckets[value] is None:
                buckets[value] = array("Q")
            buckets[value].append(code)
            if x in heads or (x%8, x+n) in tails:
                self.special.setdefault(value, array("Q")).append(code)
        self.buckets = buckets

    def unpack(self, code, value):
        return (2673+((code>>28)&511), (code>>17)&2047, self.first+((code>>13)&15),
                self.modes[(code>>10)&7], (code>>8)&3, value, code&255)

    def near(self, target):
        matches = []
        for d in range(-36,37):
            value = (target+d) & 65535
            bucket = self.buckets[value]
            if bucket:
                matches.extend((code,value) for code in bucket)
        matches.sort()
        for code,value in matches:
            yield self.unpack(code, value)
