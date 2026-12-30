"""Controlled synthetic inputs. Nothing in these tests requires console access."""

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from unittest.mock import patch

from automation.tid_inverse.__main__ import main
from automation.tid_inverse.plan import describe, keys
from automation.tid_inverse.timing import Player, Reading, keyboard, ms
from automation.tid_inverse.title_seeds import local_seed
from automation.tid_inverse.windows import _windows, window_search


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = Player("Le", "female")
        cls.goal = 12345
        cls.candidates = window_search(cls.goal, cls.p, limit=30)

    def test_prospective_only(self):
        self.assertTrue(self.candidates)
        for c in self.candidates:
            t = c.timing
            record = describe(self.p, self.goal, c)
            self.assertFalse(record["verified_run"])
            self.assertIsNone(record["observed_seed"])
            self.assertEqual(
                int(record["conditional_seed"], 16),
                local_seed(t.mode, 1835 + t.title_delay + t.title_aim),
            )
            self.assertEqual(record["estimated"], "12345")
            self.assertEqual(
                (record["base"] + c.evidence.delta + c.evidence.adjustment) & 65535, self.goal
            )
            self.assertGreaterEqual(t.f2, keyboard(self.p).saved_minimum(t.letter, t.extra))
            keys(self.p, t)

    def test_double_width_and_shift(self):
        options = _windows(2740, self.p.gender, self.p.k)
        window = next(w for w in options if w.mode == "long" and w.aim == 4 and w.op < 33000)
        self.assertEqual(window.seed, local_seed("long", 1839))
        self.assertEqual(window.seed, local_seed("long", 1840))
        self.assertGreater(window.op, 32371 + ms(4))
        self.assertLess(window.op, 32371 + ms(5))
        self.assertFalse(any(w.op < 33000 and w.aim == 5 for w in options))

    def test_exclusions_and_scope(self):
        t = self.candidates[0].timing
        r = Reading(self.p, t, self.goal, "one", 1200)
        self.assertEqual(window_search(self.goal, self.p, [r]), [])
        with self.assertRaises(ValueError):
            window_search(self.goal, self.p, [r, r])
        with self.assertRaises(ValueError):
            window_search(self.goal, replace(self.p, name="Jo"), [r])
        with self.assertRaises(ValueError):
            window_search(self.goal, replace(self.p, device="unknown"))
        for limit in (0, 101, True):
            with self.assertRaises(ValueError):
                window_search(self.goal, self.p, limit=limit)
        future = window_search(self.goal, self.p, rejected=[t])
        self.assertTrue(future)
        self.assertTrue(all(c.timing != t for c in future))

    def test_calibration_never_reuses_a_full_timing(self):
        first = self.candidates[0]
        attempts = [Reading(self.p, first.timing, self.goal - 6, "one", 1200)]
        plans = window_search(self.goal, self.p, attempts, limit=100)
        self.assertTrue(plans)
        self.assertNotIn(first.timing, [c.timing for c in plans])
        self.assertEqual(len({c.timing for c in plans}), len(plans))
        adjusted = [c for c in plans if c.origin == "visual_title_control"]
        self.assertTrue(adjusted)
        for c in adjusted:
            self.assertEqual(c.evidence.sources, ("one",))
            self.assertEqual(
                (c.evidence.baseline + c.evidence.delta + c.evidence.adjustment) & 65535, self.goal
            )
            self.assertEqual((c.timing.f1, c.timing.f2), (first.timing.f1, first.timing.f2))

    def test_cli_is_opt_in(self):
        args = [
            "tid_inverse",
            "--name",
            "Le",
            "--gender",
            "female",
            "--tid",
            "12345",
            "--window-search",
        ]
        with (
            patch.object(sys, "argv", args),
            self.assertRaises(SystemExit),
            redirect_stderr(io.StringIO()),
        ):
            main()
        with (
            patch.object(sys, "argv", args + ["--easycon", "--limit", "1"]),
            redirect_stdout(io.StringIO()) as out,
        ):
            main()
        (choice,) = json.loads(out.getvalue())
        self.assertEqual(choice["origin"], "reachable_table")
        self.assertEqual(choice["evidence"]["scope"], "conditional_only")
