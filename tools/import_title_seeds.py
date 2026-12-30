"""Convert only XORnado's MIT seeds/ folder at 2676313a10a7c02af2e71bee87a5ba235e0803ee."""
import csv
import hashlib
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1] / "automation" / "tid_inverse" / "title_data"
GAMES = ("firered", "leafgreen")


def convert(src, out):
    out.mkdir(exist_ok=True, parents=True)
    settings = [f"{sound} / {mode} / {key}" for mode in ("Help", "LR", "L=A")
                for key in (("A", "START", "L") if mode == "L=A" else ("A", "START"))
                for sound in ("Mono", "Stereo")]
    counts = []
    for game in GAMES:
        data = ["|".join(settings)]
        seeds = set()
        rowcount = 0
        paths = sorted(src.glob(game + "-title??-*.csv"))
        for path in paths:
            _, ident, press = path.stem.split("-")
            title = int(ident[5:])
            if press not in ("tap", "held") or not 1 <= title <= 40:
                raise ValueError(path)
            with path.open(encoding="utf-8-sig", newline="") as f:
                reader = csv.reader(f)
                if next(reader)[2:] != settings or next(reader)[0] != "Seed index":
                    raise ValueError(path)
                data.append(f"@{title} {press}")
                for i, (idx, time, *row) in enumerate(reader):
                    if len(row) != 14 or int(idx) != i or not time.isdecimal():
                        raise ValueError((path, idx))
                    if any(v and (len(v) != 4 or f"{int(v,16):04X}" != v) for v in row):
                        raise ValueError((path, idx))
                    seeds.update(v for v in row if v)
                    data.append(time + " " + "".join(v or "----" for v in row))
                    rowcount += 1
        basic = len(seeds)
        with (src / "second-button-ways.csv").open(encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                if row["game"].lower() == game:
                    seeds.add(row["seed"])
        counts.append((len(paths), rowcount, basic, len(seeds)))
        (out / (game + ".txt")).write_text("\n".join(data) + "\n", encoding="ascii", newline="\n")
    if counts != [(75, 53819, 65346, 65536), (76, 53851, 65378, 65536)]:
        raise ValueError(counts)
    for name in ("second-button-ways.csv", "LICENSE"):
        (out / name).write_text((src / name).read_text("utf-8").rstrip()+"\n", encoding="utf-8", newline="\n")
    for name in ("firered.txt", "leafgreen.txt", "second-button-ways.csv"):
        print(name, hashlib.sha256((out / name).read_bytes()).hexdigest())


if __name__ == "__main__":
    convert(Path(sys.argv[1]), ROOT)
