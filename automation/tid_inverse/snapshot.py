"""Optional explicit update from the numeric public research records.

Run once with python -m automation.tid_inverse.snapshot NEW_DIRECTORY.
The solver never fetches data. Refreshes need a new review of the snapshot.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

SOURCES = {
    "bench": "XiaoyuBook/auto-poke-rng/issues/133",
    "curve": "XiaoyuBook/auto-poke-rng/issues/comments/8174352559",
    "study": "axechaso/FRLG-TIDFinder/issues/3",
}


def integers(s):
    pairs = re.findall(r"(\d{4}):(-?\d+)", s)
    out = {int(x): int(y) for x, y in pairs}
    if len(pairs) != len(out):
        raise ValueError("duplicate frame")
    return out


def parse(bench, curve, study):
    raw = bench.split("## 数据", 1)[1]
    sections = re.findall(r"\x60\x60\x60text\s*(.*?)\x60\x60\x60", raw, re.S)
    s, h = map(integers, sections[:2])
    records = []
    for word in sections[2].split():
        f, n, letter, hold, left, right, tid = word.split(",")
        records.append([int(f), int(n), int(letter), int(hold), left, right, int(tid)])
    before, after = curve.split("<details><summary>整段曲线", 1)[1].split("**H（F1+F2）**")
    starts, ends = integers(before), integers(after.split("</details>")[0])
    if (len(s), len(h), len(records), len({tuple(row[:-1]) for row in records})) != (136, 136, 551, 551):
        raise ValueError("check measured source format")
    if set(starts) != set(range(2673, 2974)) or set(ends) != set(range(3060, 3360)):
        raise ValueError("incomplete curve")
    cohort = []
    for target, seed, x, n, letter, extra, actual in re.findall(
            r"\| (\d{5}) \| ([0-9A-F]{4}) \| (\d+) / (\d+) \| (\d+) \| ([^|]+) \| (\d{5}) \|", study):
        a, b = {"—": ("-", "-"), "开头第 23 帧 START": ("23/START/3", "-"),
                "结尾第 24 帧 START": ("-", "24/START/3")}[extra]
        cohort.append([int(target), seed, int(x), int(n), int(letter), a, b, int(actual)])
    if len(cohort) != 14 or len({line[0] for line in cohort}) != 12:
        raise ValueError("unexpected evaluation cohort")
    return {"S": starts, "H": ends, "measured_S": s, "measured_H": h, "records": records}, cohort


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("path", type=Path)
    args = cli.parse_args()
    inputs = {}
    for key, page in SOURCES.items():
        data = subprocess.check_output(["gh", "api", "repos/" + page], timeout=40)
        inputs[key] = json.loads(data)["body"]
    samples, cohort = parse(**inputs)
    args.path.mkdir(parents=True, exist_ok=True)
    for filename, data in (("curves.json", samples), ("cohort.json", cohort)):
        out = json.dumps(data, separators=(",", ":"), sort_keys=True).encode() + b"\n"
        with (args.path / filename).open("xb") as stream:
            stream.write(out)
        print(filename, hashlib.sha256(out).hexdigest())


if __name__ == "__main__":
    main()
