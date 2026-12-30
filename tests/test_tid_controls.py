from dataclasses import replace
import unittest

from automation.tid_inverse.calibration import boxes, coarse, corrected_siblings, menu_trials, transfers
from automation.tid_inverse.model import public_model
from automation.tid_inverse.plan import describe
from automation.tid_inverse.search import (effect_table, search, _measured_probe, _controls, _exit_probe,
                                          _realign_title, _neutral_title_probe, _retry_neutral_clock, _on_card,
                                          _title_alignment)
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

    def test_parallel_slip_requires_a_corroborated_recovery(self):
        other = replace(self.full, head="24/A/2", tail="-")
        rows = [self.row(other, 37841, "another"),
                self.row(self.full, 37842, "before"),
                self.row(replace(self.full, end=-4), self.goal+1, "after")]
        def proposals(history):
            return list(corrected_siblings(history, self.goal, public_model()))
        choice, = proposals(rows)
        self.assertEqual((choice.timing, choice.predicted), (replace(other, end=-4), self.goal))
        self.assertEqual(choice.evidence[:3], ("before", "after", "another"))
        self.assertFalse(proposals(rows[:-1]))
        for change in [dict(actual=37890), dict(home=1250), dict(player=Player("BC", "female")),
                       dict(timing=replace(other, story=3))]:
            self.assertFalse(proposals([replace(rows[0], **change), *rows[1:]]))
        self.assertFalse(proposals([*rows[:2], replace(rows[2], actual=self.goal+18)]))
        self.assertFalse(proposals([*rows[:2], replace(rows[2], timing=replace(self.full, end=4))]))

    def test_measured_probe_keeps_support_and_conflicting_phase(self):
        model = public_model()
        t = Timing(2930, 337, 90, "short")
        def options(t, value):
            return list(_measured_probe(t, self.p, model, 1, value, 1))
        choices = options(t, 65531)
        c, = [c for c in choices if c.timing.tail == "24/START/3"]
        self.assertEqual(c.evidence[:6], (65531, 6, "tail", "24/START/3", 10, 10))
        self.assertEqual(c.evidence[-2:], (True, True))
        self.assertFalse(describe(self.p, 1, c)["verified_run"])
        self.assertFalse(options(replace(t, extra=1), 65531))
        other = replace(t, f1=2694, f2=635)
        pooled, = options(other, 65531)
        self.assertFalse(pooled.evidence[-1])
        self.assertEqual(pooled.evidence[4:6], (10, 10))
        weak = options(replace(t,f1=2736,f2=610), 2)
        self.assertTrue(weak)
        self.assertTrue(all(a.origin=="pooled_single_probe" and a.evidence[4]>=3 for a in weak))
        self.assertFalse(options(replace(t,f1=2736,f2=610), 3))
        self.assertFalse(options(replace(t, f2=1234), 65531))
        self.assertFalse(options(t, 65524))

    def test_no_target_cherry_picking_or_adding_two_unknown_shifts(self):
        model = public_model()
        t = Timing(2734, 435, 90)
        options = list(_controls(t, self.p, model, {}, 1200, True))
        self.assertTrue(options)
        for opt, shift, _, evidence in options:
            borrowed = [s for s in evidence if isinstance(s, tuple) and s[0] == "cross_position"]
            self.assertLessEqual(len(borrowed), 1)
            if borrowed and (opt.head == "-" or (opt.tail == "-" and not opt.width)):
                self.assertEqual(shift, borrowed[0][3][0][0])
        self.assertFalse(any(o.head == "23/START/3" and o.width == 23
                             for o, *_ in options))
        # Once observed, even an unknown head contributes zero additional
        # shift to the card when we only change the other side.
        observed = replace(t, head="hold24")
        opts = list(_controls(observed, self.p, model, {}, 1200, True))
        self.assertTrue(all(o.head == "hold24" and e[0] == "on_card" for o, _, _, e in opts))
        self.assertTrue(any(o.tail == "24/START/3" and delta == 6 for o, delta, _, _ in opts))

    def test_recover_then_adjust_title_only(self):
        a = Timing(2930, 337, 109, "short", tail="24/START/3")
        player = Player("WV", "male")
        model = public_model()
        target = model.estimate(player, a).value
        anchor = model.estimate(player, replace(a, f1=a.f1+1, f2=a.f2-1)).value
        first = Reading(player, a, anchor, "a", 1200)
        second = Reading(player, replace(a,begin=-7,end=7), (target+64)%65536, "b", 1200)
        def move(r):
            return list(_realign_title(target,player,[first,r],model))
        result, = move(second)
        self.assertEqual(result.timing, replace(second.timing,op=32363))
        self.assertFalse(move(replace(second,home=1250)))
        self.assertFalse(move(replace(second,actual=target)))
        self.assertFalse(move(replace(second,timing=replace(a,begin=7,end=-7))))
        distant = replace(second, actual=(target+501)%65536)
        alt = replace(first, source="near", timing=replace(a,op=32363), actual=(target+5)%65536)
        again = replace(alt,source="same")
        independent = replace(again,source="different",timing=replace(again.timing,tail="-"))
        def check_pair(x):
            return list(_realign_title(target,player,[alt,x,first,distant],model))
        self.assertFalse(move(distant))
        self.assertFalse(check_pair(again))
        self.assertFalse(check_pair(replace(independent,home=1250)))
        self.assertFalse(check_pair(replace(independent,timing=replace(independent.timing,mode="long"))))
        self.assertEqual(check_pair(independent)[0].evidence[-1], ("near","different"))

    def test_title_measurement_is_not_a_paired_hit(self):
        p = Player("Kr7", "male")
        t = Timing(2694,635,103,"start",tail="24/START/3")
        r = Reading(p,t,65529,"one",1200)
        model = public_model()
        probe, = _neutral_title_probe(9,p,[r],model)
        self.assertEqual((probe.predicted, probe.timing), (15,replace(t.neutral(),mode="short")))
        self.assertEqual(probe.evidence[:4], ("one",28,-6,10))
        self.assertFalse(list(_neutral_title_probe(9,p,[replace(r,timing=replace(t,tail="23/START/3"))],model)))
        self.assertFalse(list(_neutral_title_probe(9,p,[replace(r,actual=9)],model)))
        self.assertFalse(list(_neutral_title_probe(9,p,[replace(r,timing=replace(t,head="hold24"))],model)))
        wrong = Reading(p, probe.timing, 30000, "two", 1200)
        retry, = _retry_neutral_clock(9,p,[r,wrong],model)
        self.assertEqual((retry.timing,retry.predicted), (replace(probe.timing,op=32363),15))
        self.assertFalse(list(_retry_neutral_clock(9,p,[r,replace(wrong,actual=28)],model)))
        self.assertFalse(list(_retry_neutral_clock(9,p,[r,replace(wrong,home=1250)],model)))
        self.assertFalse(list(_retry_neutral_clock(9,p,[wrong],model)))
        again = Reading(p,retry.timing,51000,"three",1200)
        mid, = _retry_neutral_clock(9,p,[r,wrong,again],model)
        self.assertEqual((mid.timing,mid.predicted), (replace(probe.timing,op=32367),15))
        self.assertFalse(list(_retry_neutral_clock(9,p,[r,wrong,replace(again,actual=30001)],model)))
        self.assertFalse(list(_retry_neutral_clock(9,p,[r,wrong,replace(again,actual=15)],model)))
        self.assertFalse(list(_retry_neutral_clock(9,p,[r,wrong,again,replace(again,source="four")],model)))

    def test_do_not_choose_the_most_convenient_title_projection(self):
        p = Player("Kr7", "male")
        t = Timing(2734,435,103,"start",head="23/START/3",width=23,begin=4)
        r = Reading(p,t,25,"one",1200)
        other = Reading(p,replace(t,mode="short"),65529,"two",1200)
        def long(rows):
            return [c.predicted for c in _on_card(0,p,rows,public_model(),{})
                    if c.origin=="title_contrast" and c.timing.mode=="long"]
        self.assertEqual(long([r]), [9])
        self.assertEqual(long([other]), [1])
        self.assertFalse(long([r,other]))
        self.assertFalse(long([other,r]))
        self.assertEqual(long([r,replace(other,actual=1)]), [9])

    def test_untried_neutral_after_stale_local_hypotheses(self):
        p = Player("Rbdv","female")
        t = Timing(2760,557,115,"long",1,op=32363)
        rows = [Reading(p,t,38891,"first",1200),
                Reading(p,replace(t,tail="23/START/3"),38893,"second",1200),
                Reading(p,replace(t,head="24/START/3",end=4),38885,"third",1200),
                Reading(p,replace(t,head="24/A/2",tail="23/START/3"),8729,"slipped",1200),
                Reading(p,Timing(2736,610,115,"long",head="22/START/4",end=-7,op=32363),
                        38862,"fourth",1200)]
        # An untried, exact, unassisted route must not be permanently
        # displaced by attempts forecast to miss at the original place.
        options = search(38884,p,rows,limit=12)
        for c in options:
            if c.origin == "fresh_neutral_probe":
                self.assertEqual(c.timing.neutral(),c.timing)
                self.assertEqual(c.predicted,38884)
                self.assertNotIn((c.timing.f1,c.timing.f2), [(2760,557),(2736,610)])
        self.assertTrue(any(c.origin=="fresh_neutral_probe" for c in options))

    def test_revisit_unresolved_short_title_after_another_pair(self):
        p = Player("Rbdv","female")
        t = Timing(2846,457,115,"short")
        a = Reading(p,t,38346,"old")
        b = Reading(p,Timing(2748,442,115,"short"),38861,"recent")
        model = public_model()
        cursor = list(_title_alignment(38884,p,[a,b],model))
        self.assertEqual(len(cursor),1)
        self.assertEqual(cursor[0].timing,replace(t,op=32363))
        self.assertEqual(cursor[0].evidence, ("old",))
        clean = replace(a,actual=38885,source="near")
        self.assertFalse(list(_title_alignment(38884,p,[a,b,clean],model)))
        tried = replace(clean,timing=cursor[0].timing)
        opts = search(38884,p,[a,b,tried],limit=5)
        self.assertNotIn(tried.timing,[c.timing for c in opts if c.origin=="title_alignment_probe"])
        self.assertEqual(opts[0].timing,replace(tried.timing,head="22/START/4"))
        self.assertEqual(opts[0].predicted,38884)

    def test_extra_page_exact_probe_is_clock_only_and_bounded(self):
        p = Player("Kr8", "male")
        t = Timing(2739, 337, 103, "short", extra=1)
        model = public_model()
        target = model.estimate(p, t).value
        a = Reading(p, t, (target + 2061) % 65536, "card")
        c, = _title_alignment(target, p, [a], model)
        self.assertEqual(c.timing, replace(t, op=32363))
        self.assertFalse(list(_title_alignment(target + 1, p, [a], model)))
        b = replace(a, timing=c.timing, source="clock")
        self.assertFalse(any(v.origin == "title_alignment_probe" and v.timing == b.timing
                             for v in search(target, p, [a, b], limit=15)))
        near = replace(a, actual=target - 1, source="near")
        self.assertFalse(list(_title_alignment(target, p, [a, near], model)))

    def test_exit_test_preserves_real_forecast_and_evidence(self):
        from collections import Counter
        from types import SimpleNamespace
        pool = {("tail", "24/A/2", 0): Counter({9: 4, 2: 2, 10: 1})}
        model = SimpleNamespace(pool=pool, effect=lambda *a, **k: (None, "unknown"))
        first = self.row(self.t, 7, "base")
        other = self.row(replace(self.t, head="24/A/2"), 65534, "head")
        def options(*cards):
            return list(_exit_probe(0, self.p, cards, model, {}))
        self.assertFalse(options(first))
        self.assertFalse(options(first,replace(other,home=1250)))
        c, = options(first,other)
        self.assertEqual(c.predicted, 7)
        self.assertEqual(c.evidence[:3], ("head", 2, 9))
        self.assertEqual(c.timing, replace(other.timing, tail="24/A/2"))
        self.assertFalse(options(first,other,replace(other,actual=65533,source="conflict")))
        self.assertFalse(options(first,other,replace(first,timing=c.timing,source="exit")))
        far = replace(other, timing=c.timing, source="far", actual=23572)
        recheck, = options(first, other, far)
        self.assertEqual((recheck.timing, recheck.predicted), (c.timing, c.predicted))
        self.assertEqual(recheck.origin, "exit_clock_recheck")
        self.assertFalse(options(first, other, far, replace(far, source="second")))
        pool["tail", "24/A/2", 0][2] = 4
        tied, = options(first,other)
        self.assertEqual(tied.predicted, other.actual)
        self.assertIsNone(tied.evidence[2])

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
