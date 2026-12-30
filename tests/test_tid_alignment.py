"""Card-only comparisons. Synthetic inputs, no hardware or external reads."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import patch

from automation.tid_inverse.__main__ import main
from automation.tid_inverse.alignment import inspect_cards, matches
from automation.tid_inverse.model import public_model
from automation.tid_inverse.timing import Player, Reading, Timing, keyboard
from automation.tid_inverse.title_seeds import local_seed


class Alignment(unittest.TestCase):
    def setUp(self):
        self.p = Player("Be", "female")
        self.t = Timing(2799, 275, 91, extra=1)

    def make(self, title=0, menu=0, entry=0, confirm=0):
        t, p = self.t, self.p
        seed = local_seed(t.mode, 1835 + title)
        value = (
            public_model()
            .base(
                t.f1 + entry - menu,
                t.f2 + confirm - entry,
                seed,
                p.gender,
                p.k + menu - title,
                keyboard(p).pages + t.extra,
                t.letter,
            )
            .value
        )
        return Reading(p, t, value, "first", 1200)

    def test_menu_separate_from_title_preserves_two_intervals(self):
        row = self.make(0, 1, 1, 1)
        self.assertNotEqual(row.actual, self.make().actual)
        found = matches(row, tolerance=0)
        self.assertTrue(
            any((m.title, m.menu, m.entry, m.confirm, m.interval) == (0, 1, 1, 1, 0) for m in found)
        )
        self.assertFalse(matches(row, radius=0, tolerance=0))

    def test_center_is_the_issued_title_slot(self):
        for delay, trim, aim in ((0, -33, -2), (0, 8, 0), (105, 50, 3), (210, 57, 3)):
            with self.subTest(delay=delay, trim=trim):
                timing = replace(self.t, op=32371 + (delay * 1000 // 60) + trim)
                seed = local_seed(timing.mode, 1835 + delay + aim)
                value = (
                    public_model()
                    .base(
                        timing.f1,
                        timing.f2,
                        seed,
                        self.p.gender,
                        self.p.k,
                        keyboard(self.p).pages + timing.extra,
                        timing.letter,
                    )
                    .value
                )
                card = Reading(self.p, timing, value, "shifted", 1200)
                record = inspect_cards([card], radius=0, tolerance=0)["cards"][0]
                self.assertEqual(record["assumed_title_shift"], aim)
                self.assertEqual(record["title"], 0)
                (match,) = record["candidates"]
                self.assertEqual(match["conditional_seed"], f"{seed:04X}")
                self.assertEqual((match["menu"], match["entry"], match["confirm"]), (0, 0, 0))

    def test_relative_wait_and_residual_wrap(self):
        row = self.make(0, 0, 1, 0)
        self.assertTrue(
            any(
                m.entry == 1 and m.confirm == 0 and m.interval == -1
                for m in matches(row, tolerance=0)
            )
        )
        row = self.make()
        model = public_model()
        with (
            patch.object(model, "base", return_value=type("Ref", (), {"value": 0})),
            patch("automation.tid_inverse.alignment._origins", return_value=((0, 0, 1, 0),)),
        ):
            (edge,) = matches(replace(row, actual=65535), radius=0, tolerance=1)
            self.assertEqual((edge.predicted, edge.residual), ("00000", 1))

    def test_limited_output_does_not_hide_ambiguity(self):
        row = self.make()
        result = inspect_cards([row], tolerance=480, limit=1)
        self.assertEqual(len(result["cards"][0]["candidates"]), 1)
        self.assertGreater(result["cards"][0]["count"], 1)
        self.assertIsNone(result["cards"][0]["title"])
        self.assertIsNone(result["common_title"])
        self.assertIsNone(result["observed_seed"])
        with self.assertRaises(ValueError):
            inspect_cards([row, row])
        with self.assertRaises(ValueError):
            inspect_cards([row, replace(row, player=Player("Ce", "female"), source="second")])

    def test_same_wait_repeated_votes_and_conflict(self):
        row = self.make()
        peer = replace(row, source="peer")
        common = inspect_cards([row, peer], tolerance=0)
        self.assertEqual(common["common_title"], 0)
        self.assertIsNone(
            inspect_cards([row, replace(peer, home=1300)], tolerance=0)["common_title"]
        )
        conflicting = replace(self.make(1, 1, 1, 1), source="different")
        self.assertIsNone(inspect_cards([row, peer, conflicting], tolerance=0)["common_title"])

    def test_cli_and_bounds(self):
        row = self.make()
        code = f"{row.actual:05d}"
        obj = {
            "name": "Be",
            "gender": "female",
            "device": self.p.device,
            "timing": asdict(self.t),
            "home_ms": 1200,
            "source": "a",
            "reads": [code, code],
            "complete": True,
            "settings_ok": True,
            "timing_ok": True,
            "visual": {"name": "Be", "gender": "female", "card": code},
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "input.jsonl"
            path.write_text(json.dumps(obj), encoding="utf-8")
            out = io.StringIO()
            args = [
                "tid_inverse",
                "--gender",
                "female",
                "--name",
                "Be",
                "--check-cards",
                "--cards",
                str(path),
                "--radius",
                "0",
                "--tolerance",
                "0",
            ]
            with patch.object(sys, "argv", args), redirect_stdout(out):
                main()
            self.assertEqual(json.loads(out.getvalue())["cards"][0]["count"], 1)
        for kw in ({"radius": -1}, {"tolerance": -1}, {"tolerance": 481}, {"radius": 5}):
            with self.assertRaises(ValueError):
                matches(row, **kw)
        with self.assertRaises(ValueError):
            matches(replace(row, player=replace(self.p, device="other")))
