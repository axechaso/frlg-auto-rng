"""Offline predictions only. The cards in these tests are synthetic."""

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from unittest.mock import patch

from automation.tid_inverse.__main__ import main
from automation.tid_inverse.plan import describe, keys
from automation.tid_inverse.timing import Player, Reading, Timing, keyboard, ms
from automation.tid_inverse.windows import window_search


class CenteredSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = Player("Le", "female")
        cls.goal = 12345
        cls.initial = window_search(cls.goal, cls.p, prefer_center=True, limit=25)

    def test_launch_constraints(self):
        self.assertTrue(self.initial)
        self.assertEqual(self.initial[0].timing.title_aim, 0)
        for c in self.initial:
            self.assertIn(c.timing.title_delay, (0, 210))
            self.assertGreaterEqual(
                c.timing.f2,
                keyboard(self.p).saved_minimum(c.timing.letter, c.timing.extra),
            )
            keys(self.p, c.timing)
            proof = describe(self.p, self.goal, c)
            self.assertIsNone(proof["observed_seed"])
            self.assertFalse(proof["verified_run"])
            self.assertEqual(
                (proof["base"] + c.evidence.delta + c.evidence.adjustment) & 65535,
                self.goal,
            )

    def test_preserve_subframe_offset_for_comparison(self):
        p = Player("Bex2", "male")
        t = Timing(2773, 405, 90, mode="start", op=32387, head="24/A/2")
        row = Reading(p, t, 65310, "prior", 1200)
        first, second = window_search(65316, p, [row], prefer_center=True, limit=2)
        self.assertEqual(first.origin, "retitle")
        self.assertEqual(first.timing, replace(t, mode="long", op=t.op + ms(210)))
        self.assertEqual(second.timing, replace(t, tail="24/START/3"))
        self.assertEqual(second.evidence.adjustment, 6)
        self.assertEqual(second.evidence.sources, ("prior",))

    def test_letter_probe_retains_actual_instead_of_claiming_hit(self):
        t = self.initial[0].timing
        row = Reading(self.p, t, self.goal + 4, "first", 1200)
        options = window_search(self.goal, self.p, [row], prefer_center=True, limit=50)
        guess = next(c for c in options if c.origin == "letter_probe")
        self.assertEqual(guess.predicted, row.actual)
        self.assertEqual(guess.evidence.scope, "unknown_letter_effect")
        self.assertEqual(abs(guess.timing.letter - t.letter), 4)
        self.assertEqual(replace(guess.timing, letter=t.letter), t)
        record = describe(self.p, self.goal, guess)
        self.assertEqual(record["estimated_error"], 4)
        later = window_search(
            self.goal,
            self.p,
            [row],
            rejected=[guess.timing],
            prefer_center=True,
            limit=50,
        )
        self.assertFalse(any(c.timing in (guess.timing, t) for c in later))

    def test_confirmed_target_and_scope(self):
        row = Reading(self.p, self.initial[0].timing, self.goal, "first", 1200)
        self.assertEqual(
            window_search(self.goal, self.p, [row], prefer_center=True), []
        )
        with self.assertRaises(ValueError):
            window_search(self.goal, self.p, [row, row], prefer_center=True)
        with self.assertRaises(ValueError):
            window_search(
                self.goal, replace(self.p, gender="male"), [row], prefer_center=True
            )

    def test_requires_explicit_selection(self):
        base = [
            "tid_inverse",
            "--name",
            "Le",
            "--gender",
            "female",
            "--tid",
            "12345",
            "--easycon",
            "--prefer-center",
        ]
        with (
            patch.object(sys, "argv", base),
            self.assertRaises(SystemExit),
            redirect_stderr(io.StringIO()),
        ):
            main()
        with (
            patch.object(sys, "argv", [*base, "--window-search", "--limit", "1"]),
            redirect_stdout(io.StringIO()) as out,
        ):
            main()
        (first,) = json.loads(out.getvalue())
        self.assertEqual(first["origin"], self.initial[0].origin)
        self.assertEqual(first["timing"]["op"], self.initial[0].timing.op)
