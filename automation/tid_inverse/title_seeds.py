"""Offline English Switch title tables. Only one physical route has a local VB anchor.

Data: Xenon-Hacks/XORnado v1.0.1, seeds/ (MIT, see title_data/LICENSE).
Table indices, game VBs, and controller milliseconds are separate coordinates.
"""
import argparse
import csv
from functools import lru_cache
import hashlib
import json
from pathlib import Path

HASH = {
    "firered.txt": "7c68e917053b61e54a32e66034f9fe93a48886dd13a2103fd5709a6de86777d4",
    "leafgreen.txt": "be127b813f5e17f8e48ff8da3889c94a6ea71d7fa90148c0599655c353db3ce0",
    "second-button-ways.csv": "32f743d132513c27b67497690e65c8c2cc6b3779974eaa7a5adfc988c9561cf9",
}
LOCAL_KEYS = {"long": ("held", "A"), "short": ("tap", "A"), "start": ("held", "START")}


def _data(name):
    if name not in HASH:
        raise ValueError("unknown seed table")
    raw = (Path(__file__).with_name("title_data") / name).read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != HASH[name]:
        raise ValueError("title seed table changed")
    return raw.decode("ascii").splitlines()


@lru_cache(maxsize=2)
def _book(game):
    lines = _data(game + ".txt")
    columns = lines[0].split("|")
    tables = {}
    for line in lines[1:]:
        if line.startswith("@"):
            n, kind = line[1:].split()
            rows = tables[int(n), kind] = []
        else:
            rows.append(line)
    return columns, tables


def lookup(game, title, kind, index, sound="Mono", mode="Help", key="A"):
    """Return an integer (including zero), or None only for unmeasured cells."""
    columns, tables = _book(game)
    if type(title) is not int or (title, kind) not in tables:
        raise ValueError("title pass unavailable")
    rows = tables[title, kind]
    if type(index) is not int or not 0 <= index < len(rows):
        raise ValueError("index outside this title table")
    start = 4 * columns.index(f"{sound} / {mode} / {key}")
    cell = rows[index].split()[1][start:start+4]
    return None if cell == "----" else int(cell, 16)


@lru_cache(maxsize=128)
def local_seed(button, vb):
    if button not in LOCAL_KEYS or type(vb) is not int:
        raise ValueError("unknown local timing")
    kind, key = LOCAL_KEYS[button]
    return lookup("firered", 1, kind, vb - 1835 + 110, key=key)


def ways(game, seed):
    """All matching lookup routes, including second-button research entries.

    Do not schedule any of these as EasyCon events without a device calibration.
    """
    if type(seed) is not int or not 0 <= seed <= 65535:
        raise ValueError("expected a 16-bit seed")
    wanted = f"{seed:04X}"
    columns, tables = _book(game)
    for (title, kind), rows in tables.items():
        for idx, line in enumerate(rows):
            if wanted not in line:
                continue
            units, cells = line.split()
            for col, setting in enumerate(columns):
                if cells[4*col:4*col+4] == wanted:
                    yield dict(title=title, kind=kind, index=idx, time16=int(units),
                               setting=setting, second_button=None)
    for row in csv.DictReader(_data("second-button-ways.csv")):
        if row["game"].lower() == game and row["seed"] == wanted:
            yield row


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="Inspect documented title routes without sending keys")
    cli.add_argument("game", choices=["firered", "leafgreen"])
    cli.add_argument("seed", type=lambda s: int(s, 16))
    q = cli.parse_args()
    print(json.dumps(list(ways(q.game, q.seed)), indent=2))
