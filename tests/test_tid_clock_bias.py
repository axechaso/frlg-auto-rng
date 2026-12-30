import unittest
from dataclasses import replace
from math import exp
from unittest.mock import patch

from automation.tid_inverse import clock_bias as bias
from automation.tid_inverse.model import public_model
from automation.tid_inverse.slips import Hypothesis, _agreement, clock_history, corrections
from automation.tid_inverse.timing import Player, Reading, Timing


class BiasTests(unittest.TestCase):
    def test_single_card_keeps_competing_offsets_under_one_seed(self):
        h = Hypothesis(0, 1, 2, 0, -30, .15)
        points = bias.single_card([h, replace(h, title=1, error=0),
                                   replace(h, error=70), replace(h, ok=41),
                                   replace(h, entry=16), replace(h, error=481),
                                   replace(h, entry=3, error=480)])
        self.assertEqual(len(points), 2)
        self.assertAlmostEqual(sum(p.share for p in points), 1.)
        self.assertAlmostEqual(points[0].share/points[1].share, exp(8/40 + 450/350))
        self.assertEqual(bias.single_card([]), ())
        self.assertEqual(bias.sample(points, (.5, -.5)), ((.5, 2.5, 30), (2.5, 2.5, 480)))

    def test_reject_distant_best_before_learning(self):
        main = bias.Point(10, 25, 5, .6)
        alt = bias.Point(2, 2, 400, .4)
        self.assertEqual(bias.sample((main, alt), (0., 0.)), ())
        self.assertEqual(bias.sample((replace(main, ok=24), alt), (0., 0.)), ((2., 2., 400),))
        self.assertIsNone(bias.fit(()))

    def test_common_shift_may_preserve_only_the_wait(self):
        fixed = Hypothesis(0, -1, 0, 0, 11, .1)
        alt = Hypothesis(1, 0, 1, 2, 8, .9)
        self.assertEqual(_agreement([alt, fixed]), {"entry": None, "wait": 1})
        self.assertEqual(_agreement([replace(alt, ok=0), fixed]), {"entry": None, "wait": None})
        self.assertEqual(_agreement([alt]), {"entry": None, "wait": None})
        self.assertEqual(_agreement([replace(fixed, ok=28)]), {"entry": None, "wait": None})

    def test_discrete_moments_with_ambiguity_and_fractional_trims(self):
        # Independent dense evaluation over all integer pairs in [-10,10]^2.
        a = ((4, -1, 8), (3, 0, 450))
        b = ((2, -2, 14), (4.6, -1.3, 420))
        stats = bias.fit((a,)*6 + (b,))
        for actual, expected in zip(stats, ((2.86108172644, .87960381429),
                                            (-.24887212447, .87028212407))):
            for value, ref in zip(actual, expected):
                self.assertAlmostEqual(value, ref, places=9)
        self.assertEqual(bias.fit((b,)+(a,)*20), bias.fit((a,)*20))
        self.assertEqual(bias.correction(stats, (0., 0.)), (-3., 3.))

    def test_relative_wait_and_absolute_entry(self):
        t = Timing(2800, 410, 90, begin=5, end=-5)
        self.assertEqual(bias.offsets(t), (.3, 0.))
        self.assertEqual(bias.correction(((2., .8), (2., .8)), (0., 0.)), (-2., 0.))
        self.assertEqual(bias.correction(((.99, .1), (-2., 1.5)), (0., 0.)), (0., 0.))
        self.assertEqual(bias.correction(((-1.5, .1), (1.5, .1)), (0., 0.)), (1., -3.))

    def test_clock_fit_is_scoped_and_never_reads_another_player(self):
        t = Timing(2800, 410, 90)
        p = Player("A", "male")
        model = public_model()
        first = Reading(p, t, model.estimate(p, t).value, "one", 1200)
        old = [replace(first, source=str(i)) for i in range(23)]
        bad = [replace(first, home=900), replace(first, player=replace(p, gender="female")),
               replace(first, timing=replace(t, head="openB")),
               replace(first, timing=replace(t, mode="short")),
               replace(first, timing=replace(t, op=t.op+1750))]
        result = clock_history(old + bad + [first], model)
        self.assertEqual(result["sources"], [str(i) for i in range(4, 23)]+["one"])
        self.assertTrue(result["last_accepted"])
        self.assertEqual(result["last"]["gap"], 0)
        self.assertIsNone(clock_history([replace(first, player=replace(p, device="other"))], model))

    def test_persistent_opposite_error_blocks_only_contradictory_move(self):
        t, p, model = Timing(2800, 410, 90), Player("A", "male"), public_model()
        goal = model.estimate(p, t).value
        one = Reading(p, t, model.estimate(p, replace(t, f2=411)).value, "a", 1200)
        rows = [one, replace(one, source="b")]
        result = dict(last_accepted=True, sources=["a","b"], delta_frames=dict(entry=0., wait=1.))
        with patch("automation.tid_inverse.slips.clock_history", return_value=result):
            self.assertFalse(list(corrections(goal, rows, model)))
            result["delta_frames"]["wait"] = -1.
            opt, = corrections(goal, rows, model)
            self.assertEqual(opt.timing.end, -4)
