"""Offline unit tests for reusing a card without assuming it hit its planned title."""

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from unittest.mock import patch

from automation.tid_inverse.__main__ import main
from automation.tid_inverse.model import public_model, seed_delta
from automation.tid_inverse.plan import describe
from automation.tid_inverse.retarget import title_probes
from automation.tid_inverse.timing import Player, Reading, Timing
from automation.tid_inverse.title_seeds import local_seed


class RetargetTests(unittest.TestCase):
    def setUp(self):
        self.p = Player("Be", "female")
        self.t = Timing(2799, 275, 91, extra=1)
        self.target = public_model().estimate(self.p, self.t).value

        def cost(offset):
            seed = local_seed(self.t.mode, 1835 + offset)
            return seed_delta(self.t.f1, seed, self.p.gender, self.p.k)

        self.r = Reading(self.p, self.t, (self.target + cost(1) - cost(0)) % 65536, "record", 1200)

    def test_aim_is_not_the_nominal_or_observed_seed(self):
        candidates = title_probes(self.target, [self.r])
        self.assertTrue(candidates)
        c = candidates[0]
        self.assertEqual(c.evidence.aim, -2)
        self.assertEqual(c.timing, replace(self.t, op=self.t.op - 33))
        self.assertEqual(c.predicted, self.target)
        record = describe(self.p, self.target, c)
        self.assertIsNone(record["observed_seed"])
        self.assertNotEqual(record["nominal_seed"], record["conditional_seed"])
        self.assertEqual(int(record["conditional_seed"], 16), local_seed("long", 1833))
        self.assertEqual(record["evidence"]["source"], "record")
        self.assertEqual(record["assumed_title_shift"], -2)
        for opt in candidates:
            t = opt.timing
            self.assertEqual((t.f1, t.f2, t.letter, t.extra, t.begin, t.end), (2799, 275, 91, 1, 0, 0))
            self.assertEqual(
                (opt.evidence.baseline + opt.evidence.delta + opt.evidence.tap) % 65536, self.target
            )
        missed = replace(self.r, timing=c.timing, source="other")
        self.assertNotIn(c.timing, [x.timing for x in title_probes(self.target, [self.r, missed])])

    def test_no_probes_after_hit_or_with_unusable_evidence(self):
        self.assertFalse(title_probes(self.r.actual, [self.r]))
        self.assertFalse(title_probes(self.target, []))
        self.assertFalse(title_probes(self.target, [replace(self.r, home=0)]))
        self.assertFalse(
            title_probes(self.target, [replace(self.r, player=replace(self.p, device="other"))])
        )
        with self.assertRaises(ValueError):
            title_probes(self.target, [self.r, self.r])
        with self.assertRaises(ValueError):
            title_probes(
                self.target, [self.r, replace(self.r, source="z", player=Player("Ce", "female"))]
            )
        with patch("automation.tid_inverse.retarget.matches", return_value=[]):
            self.assertFalse(title_probes(self.target, [self.r]))

    def test_command_does_not_fall_back_to_regular_search(self):
        args = [
            "tid_inverse",
            "--name",
            self.p.name,
            "--gender",
            self.p.gender,
            "--tid",
            str(self.target),
            "--cards",
            "unused.jsonl",
            "--easycon",
            "--probe-title",
            "--limit",
            "1",
        ]
        for row, count in ((self.r, 1), (replace(self.r, actual=self.target), 0)):
            out = io.StringIO()
            with (
                patch.object(sys, "argv", args),
                redirect_stdout(out),
                patch("automation.tid_inverse.__main__.read_cards", return_value=[row]),
                patch("automation.tid_inverse.__main__.search", side_effect=AssertionError()),
            ):
                main()
            self.assertEqual(len(json.loads(out.getvalue())), count)

    def test_a_shared_offset_can_be_ambiguous(self):
        # Both title and menu can have several plausible offsets even if F2 agrees.
        row = replace(self.r, actual=self.target - 1)
        self.assertFalse(title_probes(self.target, [row]))
        self.assertFalse(title_probes(self.target, [row, replace(row, source="repeat")]))
