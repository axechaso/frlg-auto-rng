from dataclasses import replace
import unittest

from automation.tid_inverse.calibration import boxes, coarse, menu_trials, transfers
from automation.tid_inverse.model import public_model
from automation.tid_inverse.plan import describe
from automation.tid_inverse.search import effect_table, search
from automation.tid_inverse.timing import Player, Reading, Timing


class CardControls(unittest.TestCase):
    """Synthetic cards in a neighbourhood of the public timing model."""
    def setUp(self):
        self.p = Player("AC", "female")
        self.t = Timing(2819, 267, 90, "start", 1)
        self.full = replace(self.t, head="hold24", tail="24/A/2")
        self.goal = 17615

    def row(self, t, value, src, home=1200):
        return Reading(self.p, t, value, src, home)

    def test_replay_without_future_card(self):
        t = self.full
        corrected = replace(t, end=-4)
        early = replace(corrected, story=-6)
        mid = replace(corrected, story=-3)
        rows = [self.row(self.t, 17608, "old-a", 1250),
                self.row(replace(self.t, tail=t.tail), 17622, "old-b"),
                self.row(t, 37842, "far")]
        model = public_model()
        self.assertEqual(next(coarse(rows[-1], self.goal, model)).timing, corrected)
        rows.append(self.row(corrected, 18204, "corrected", 1250))
        self.assertEqual(next(menu_trials(rows, self.goal, model)).timing, early)
        self.assertFalse(list(coarse(rows[-1], self.goal, model)))
        rows.append(self.row(early, 63114, "early-a"))
        self.assertEqual(next(menu_trials(rows, self.goal, model)).origin, "menu_clock_recheck")
        rows.append(self.row(early, 17693, "early-b"))
        self.assertEqual(next(menu_trials(rows, self.goal, model)).timing, mid)
        rows.append(self.row(mid, 17629, "middle"))
        choice = search(self.goal, self.p, rows, limit=1)[0]
        self.assertEqual((choice.origin, choice.timing, choice.predicted),
                         ("control_transfer", replace(mid, tail="-"), self.goal))
        d = describe(self.p, self.goal, choice)
        self.assertEqual((d["menu_after_title_ms"], d["guide_after_title_ms"]), (6764, 7764))
        self.assertEqual(d["exit"], [[4446, "A", 50]])
        self.assertIsNone(d["observed_seed"])
        self.assertFalse(d["verified_run"])

    def test_multiple_paths_not_learned_as_single_shift(self):
        other = replace(self.full, tail="23/START/3")
        pivot = replace(other, head="-")
        rows = [self.row(pivot, 17614, "a"), self.row(pivot, 17616, "b"),
                self.row(replace(self.full, head="-"), 17622, "c"),
                self.row(other, 17609, "d"), self.row(other, 17990, "e")]
        result, = boxes(rows, self.goal)
        self.assertEqual(result.timing, self.full)
        self.assertEqual(result.predicted, 17616)
        self.assertEqual(result.evidence[:4], (1200, (0, 2), 2, 4))
        self.assertFalse(list(transfers(rows, self.goal)))
        self.assertFalse(list(boxes(rows[:-2]+[replace(rows[3], home=1250)], self.goal)))

    def test_wraparound_and_identity(self):
        t = replace(self.full, story=-3, end=-4)
        rows = [self.row(self.t, 65529, "a", 1250),
                self.row(replace(self.t, tail=t.tail), 7, "b"), self.row(t, 14, "c")]
        transfer, = transfers(rows, 0)
        self.assertEqual(transfer.predicted, 0)
        self.assertEqual(transfer.evidence[5], -14)
        foreign = replace(rows[0], player=Player("AC", "male"))
        self.assertFalse(any(c.origin == "control_transfer"
                             for c in search(0, self.p, [foreign, *rows[1:]], limit=8)))
        self.assertFalse(list(transfers(rows+[self.row(self.t, 2, "conflict")], 0)))

    def test_shifted_title_requires_its_own_card_anchor(self):
        model = public_model()
        t = replace(self.t, op=32363)
        target = model.estimate(self.p, t).value
        late = model.estimate(self.p, replace(t, f2=t.f2+1)).value
        miss = self.row(replace(t, head="hold24"), late, "miss")
        anchor = self.row(t, (target+7) % 65536, "near")
        for prior in ([], [replace(anchor, timing=self.t)],
                      [replace(anchor, player=Player("AC", "male"))],
                      [replace(anchor, timing=replace(t, letter=91))],
                      [replace(anchor, actual=(target+100) % 65536)]):
            self.assertFalse(list(coarse(miss, target, model, prior)))
        fixed = next(coarse(miss, target, model, [anchor]))
        self.assertEqual(fixed.timing, replace(miss.timing, end=-4))

    def test_story_clock_isolated(self):
        for story in (-6, -3, 0, 3, 6):
            replace(self.t, story=story).validate(self.p)
        for story in (1, -9, 2.5, False):
            with self.assertRaises(ValueError):
                replace(self.t, story=story).validate(self.p)
        self.assertFalse(effect_table([self.row(self.t, 20, "a"),
            self.row(replace(self.t, story=-3, head="hold24"), 16, "b")]))
        with self.assertRaises(ValueError):
            replace(self.t, story=-3).validate(Player("A", "male", reference=True))
