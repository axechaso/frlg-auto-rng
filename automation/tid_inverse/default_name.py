from dataclasses import dataclass


# Lengths only, in the order of oak_speech.c and new_game_intro.inc (BPRE).
LENGTHS = {
    "male": (3,4,3,4,4,3,5,4,5,4,6,5,4,3,3,5,3,4,4),
    "female": (3,4,3,4,6,7,5,5,5,4,6,3,4,4,4,5,3,4,4),
}


def draw(seed, steps):
    """Advance the game's non-security RNG to the default-name draw."""
    if not (0 <= seed <= 65535 and steps > 0):
        raise ValueError("seed or draw index outside the measured domain")
    # Affine jump ahead, preserving 32-bit wraparound.
    a,b=1103515245,24691
    while steps:
        if steps & 1:
            seed=(a*seed+b)&0xffffffff
        a,b=a*a&0xffffffff,(a+1)*b&0xffffffff
        steps>>=1
    return seed>>16


def path_counts(r):
    """Count executed Thumb instructions, taken internal branches and rotates.

    Count 4-bit groups of the quotient. In the last group the three tests
    below the units bit can be undone in the library routine's epilogue.
    """
    if not 0 <= r <= 65535:
        raise ValueError("16-bit dividend required")
    if r < 19:
        return 6,0,0
    d=19
    steps,branches=17,3
    while d<r:
        d*=16
        steps+=7
        branches+=1
    restored=rotates=0
    while True:
        steps+=15
        branches+=1
        for j in range(4):
            unit=d>>j
            if r<unit:
                branches+=1
            else:
                r-=unit
                steps+=6 if j else 1
                rotates+=int(j!=0)
                if d==19 and j:
                    restored+=1
        if not r:
            break
        steps+=2
        if d==19:
            break
        steps+=2
        d>>=4
    if restored:
        return steps+21+2*restored,branches+4-restored,rotates+3
    return steps+6,branches,rotates


def counts(r):
    return path_counts(r)[:2]


@dataclass(frozen=True)
class DrawCost:
    high: int
    length: int
    instructions: int
    branches: int
    rotates: int

    @property
    def cost(self):
        if self.high<19 or self.length==7:
            raise ValueError("short modulo path or full-length name needs separate timing")
        return 26*self.length+2*self.instructions+6*self.branches


def at_draw(seed,steps,gender):
    if gender not in LENGTHS:
        raise ValueError("invalid gender")
    r=draw(seed,steps)
    return DrawCost(r,LENGTHS[gender][r%19],*path_counts(r))


def sample(seed,f1,gender,k):
    if f1<=0:
        raise ValueError("invalid F1")
    return at_draw(seed,2*f1+k,gender)
