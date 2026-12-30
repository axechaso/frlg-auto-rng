"""Compile a frozen TIDFinder round to timed 8-byte reports for offline replay."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from automation.tid_inverse.plan import keys
from automation.tid_inverse.timing import Player, Timing, TITLE, ms, keyboard, EN_SAVED_F2_MS

# Import the existing byte codec alone. easycon.__init__ loads the camera and
# serial stack, which are intentionally absent here.
_spec = importlib.util.spec_from_file_location("report_codec", ROOT / "easycon/protocol.py")
codec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(codec)


def packet(button):
    report = codec.SwitchReport()
    if button in ("A", "B", "PLUS", "MINUS"):
        report.button = getattr(codec.SwitchButton, button)
    elif button == "DOWN":
        report.hat = codec.SwitchHAT.BOTTOM
    elif button in ("LS UP", "LS DOWN"):
        report.ly = 0 if button == "LS UP" else 255
    elif button in ("LS LEFT", "LS RIGHT"):
        report.lx = 0 if button == "LS LEFT" else 255
    elif button is not None:
        raise ValueError("unsupported key")
    return report.get_bytes()


def presses(player, timing):
    """Offsets from launch A, excluding the launch and all visual decisions."""
    left, nav, right = keys(player, timing)
    yield "FinderBoot", "Finder标题", 0, *TITLE[timing.mode]
    yield "FinderEdge", "Finder标题", 5750 + timing.story, "DOWN", 42
    for i in range(55):
        at = i * 1000 if i < 9 else 8800 + (i - 9) * 400
        key = "DOWN" if player.gender == "female" and i == 52 else "A"
        yield "FinderEdge", "Finder标题", 6767 + timing.story + at, key, 42
    for tag, group in (("Finder取名", left + nav), ("末段基点", right)):
        for at, button, width in group:
            yield "FinderEdge", tag, at, button, width


def verified_round(project: Path):
    plan = json.loads((project / "plan.json").read_bytes())
    src = (project / "main.ecs").read_bytes()
    if hashlib.sha256(src).hexdigest() != plan["main_sha256"]:
        raise ValueError("script digest mismatch")
    trial = plan["tid_finder_trial"]
    if (trial.get("inverse_version") != 1 or plan["tid_no_save_bootstrap"] is not False
            or trial["card_loop"]["rounds"] != 1 or trial["seed"] is not None):
        raise ValueError("expected one visual-only inverse round with an existing save")
    t = Timing(**trial["schedule"])
    p = Player(trial["name"], trial["gender"], trial["device"])
    if t.f2 < keyboard(p).saved_minimum(t.letter, t.extra):
        raise ValueError("F2 is too short for the saved-game template or name path")
    text = src.decode("utf-8-sig").replace("\r\n", "\n")
    req = plan["tid_request"]
    if (req.get("f2_fixed_delay") != EN_SAVED_F2_MS or
            req.get("f2_target_frame") != 2*t.f2):
        raise ValueError("unsupported F2 delay or inconsistent F2 target")
    # The original English OP fields are in 120 Hz UI units. Do not use
    # ms(), which takes the 60 Hz nominal game-frame coordinate.
    fixed = req["op_fixed_delay"]
    target = req["op_target_frame"]
    correction = req["op_correction"]
    if (trial.get("profile") != "fr_en_ns1_retail" or p.device != "ns1-fr-en"
            or req["nx_model"] != 1 or fixed != 30600
            or type(target) is not int or type(correction) is not int):
        raise ValueError("expected the NS1 English FireRed route")
    fixed_frame = (fixed * 750009 + 6249999) // 6250000
    if fixed + correction + (target - fixed_frame) * 6250000 // 750009 != t.op:
        raise ValueError("OP correction differs from schedule")
    for field, value in (("OP目标帧", target), ("OP脚本固定延迟", fixed), ("OP修正", correction)):
        if not re.search(rf"(?m)^\${field} = {value}$", text):
            raise ValueError("missing OP field")
    markers = re.findall(r"(?m)^[ \t]*# (FinderBoot|FinderEdge) \$(\w+) (\d+) ([A-Z ]+) (\d+)$", text)
    found = [(kind, tag, int(dt), key, int(w)) for kind, tag, dt, key, w in markers]
    expected = [("FinderBoot", "Finder启动", 0, "A", 50), *presses(p, t)]
    if (sorted(found) != sorted(expected)
            or re.findall(r"\$Finder取名 = \$Finder标题 \+ (\d+)", text) != [str(ms(t.f1+886)+t.begin)]
            or re.findall(r"\$末段修正 = (-?\d+)\n", text) != [str(t.end)]):
        raise ValueError("schedule differs from script markers")
    return p, t


def compile_edges(player, timing, *, op_us=0, begin_us=0, end_us=0):
    # Experimental fractional offsets are explicit. A blank run reproduces
    # the original millisecond plan exactly, including measured tap widths.
    if any(type(x) is not int or abs(x) > 999 for x in (op_us, begin_us, end_us)):
        raise ValueError("fractional correction must be within +/-999 us")
    title = timing.op * 1000 + op_us
    entry = title + (ms(timing.f1 + 886) + timing.begin) * 1000 + begin_us
    bases = {"Finder标题": title, "Finder取名": entry,
             "末段基点": entry + timing.end * 1000 + end_us}
    edges = []
    for _, tag, at, button, width in presses(player, timing):
        down = bases[tag] + at * 1000
        edges.extend(((down, packet(button)), (down + width * 1000, packet(None))))
    if any(b[0] - a[0] < 30_000 for a, b in zip(edges, edges[1:])):
        raise ValueError("non-monotonic reports or gap under 30 ms")
    return edges


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    for field in ("op", "begin", "end"):
        parser.add_argument("--" + field + "-us", type=int, default=0)
    options = vars(parser.parse_args())
    player, timing = verified_round(options.pop("project"))
    for at, data in compile_edges(player, timing, **options):
        print(f"{at}\t{data.hex()}")


if __name__ == "__main__":
    main()
