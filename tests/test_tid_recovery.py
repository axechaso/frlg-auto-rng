"""No hardware. Synthetic cards for joint phase/pulse recovery."""

import unittest
from dataclasses import replace
from unittest.mock import patch

from automation.tid_inverse.model import public_model, seed_delta
from automation.tid_inverse.plan import describe
from automation.tid_inverse.recovery import recovery
from automation.tid_inverse.slips import Hypothesis
from automation.tid_inverse.timing import Player, Reading, Timing
from automation.tid_inverse.title_seeds import local_seed


class Recovery(unittest.TestCase):
    def setUp(self):
        self.model = public_model()

    def test_deadline_not_inferred_from_id_order(self):
        p = Player("Be", "female")
        t = Timing(2799, 275, 91, extra=1)
        goal = self.model.estimate(p, t).value
        diff = seed_delta(t.f1, local_seed("long", 1836), "female", p.k) - seed_delta(
            t.f1, local_seed("long", 1835), "female", p.k
        )
        old = Reading(p, t, (goal + diff) & 65535, "earlier", 1200)
        top = recovery(goal, [old], self.model)[0]
        self.assertEqual(top.origin, "title_realign")
        self.assertEqual(top.timing, replace(t, op=t.op - 8))
        self.assertEqual(top.predicted, goal)
        self.assertIsNone(describe(p, goal, top)["observed_seed"])
        latest = replace(old, timing=top.timing, source="new")
        self.assertNotIn(top.timing, [c.timing for c in recovery(goal, [old, latest], self.model)])
        self.assertFalse(recovery(goal, [replace(old, actual=goal)], self.model))

    def test_title_and_pulse_must_sum_to_goal(self):
        p = Player("Cat", "male")
        t = Timing(2714, 405, 98, "short", 1)
        v = self.model.estimate(p, t).value
        r = Reading(p, t, v, "first", 1200)
        other = replace(t, op=t.op + 1750, mode="long", tail="24/START/3")
        candidates = recovery((v - 10) & 65535, [r], self.model)
        (hit,) = [c for c in candidates if c.timing == other]
        self.assertEqual((hit.origin, hit.evidence[5:8]), ("title_pulse", (-16, 6, "pooled")))
        self.assertNotIn(other, [c.timing for c in recovery((v - 9) & 65535, [r], self.model)])
        self.assertFalse(recovery((v - 10) & 65535, [replace(r, home=0)], self.model))
        with patch(
            "automation.tid_inverse.recovery.explain",
            return_value=(Hypothesis(0, 0, 1, 0x2CDA, 0, 1.0),),
        ):
            self.assertFalse(recovery((v - 10) & 65535, [r], self.model))
