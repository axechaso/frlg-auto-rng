"""Check a RAM replay against its plan and measure host lateness in microseconds."""
import argparse
import csv
import json
from math import ceil
from pathlib import Path


def _pct(values, rank):
    return round(sorted(values)[ceil(len(values) * rank / 100) - 1], 3)


def score(plan, rows):
    if not plan or len(rows) != len(plan) or len(rows) % 2:
        raise ValueError("expected one receipt per edge and complete presses")
    freq, guard = int(rows[0]["freq"]), int(rows[0]["guard"])
    if not 1_000_000 <= freq <= 10_000_000_000 or not 0 <= guard <= 10_000:
        raise ValueError("invalid clock or guard")
    submit, finish, wake = [], [], []
    origin = None
    last_exit = -1
    for i, ((us, data), r) in enumerate(zip(plan, rows)):
        due, woke, entered, done = (int(r[k]) for k in ("due", "wake", "enter", "exit"))
        if (int(r["edge"]) != i or bytes.fromhex(r["hex"]) != data
                or int(r["freq"]) != freq or int(r["guard"]) != guard):
            raise ValueError("packet, order or counter changed")
        offset = (us * freq + 999999) // 1000000
        if origin is None:
            origin = due - offset
        if (due != origin + offset or not last_exit <= woke <= entered <= done
                or entered < due):
            raise ValueError("clock discontinuity, early event or unplanned offset")
        submit.append((entered - due) * 1_000_000 / freq)
        finish.append((done - due) * 1_000_000 / freq)
        wake.append((woke - due) * 1_000_000 / freq)
        last_exit = done
    width = [abs(b - a) for a, b in zip(submit[::2], submit[1::2])]
    return dict(scope="host_ram_only", edges=len(rows), guard_us=guard,
                p50_us=_pct(submit, 50), p95_us=_pct(submit, 95),
                p99_us=_pct(submit, 99), max_us=max(submit),
                p99_finish_us=_pct(finish, 99), p99_width_error_us=_pct(width, 99),
                over_1ms=sum(t > 1000 for t in submit),
                over_6ms=sum(t > 6000 for t in submit),
                wake_over_6ms=sum(t > 6000 for t in wake))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("trace", type=Path)
    opt = parser.parse_args()
    plan = [(int(t), bytes.fromhex(data)) for t, data in
            (line.split("\t") for line in opt.plan.read_text("utf-8-sig").splitlines())]
    with opt.trace.open(encoding="utf-8-sig", newline="") as source:
        print(json.dumps(score(plan, list(csv.DictReader(source))), indent=2))


if __name__ == "__main__":
    main()
