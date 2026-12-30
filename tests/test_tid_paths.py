"""Portable regression. No physical input, private receipts or filesystem caches."""
from dataclasses import replace
import unittest

from automation.tid_inverse.path_index import PathIndex
from automation.tid_inverse.search import search
from automation.tid_inverse.timing import (Player, Timing, Reading, keyboard,
                                          EN_SAVED_F2_TICKS, EN_SAVED_F2_MIN)


class TestIndex(unittest.TestCase):
    def test_saved_floor_depends_on_name_letter_and_turns(self):
        self.assertEqual((EN_SAVED_F2_TICKS,EN_SAVED_F2_MIN),(511,256))
        short=keyboard(Player("AC","male"))
        self.assertEqual(short.saved_minimum(short.first),256)
        long=keyboard(Player("Axq9","female"))
        self.assertGreater(long.saved_minimum(long.first),256)
        self.assertEqual(long.saved_minimum(long.first+1,1),long.saved_minimum(long.first)+41)
        with self.assertRaises(ValueError):
            search(123, Player("A","male",reference=True),easycon=True)

    def test_saved_filter_before_limit_and_previous_card(self):
        p=Player("AC","male")
        prior=Reading(p,Timing(2819,255,90),32109,"other host",1200)
        self.assertEqual(search(32109,p,[prior],limit=1)[0].timing.f2,255)
        for rows in ([],[prior]):
            opts=search(32109,p,rows,limit=4,easycon=True)
            self.assertEqual(opts,search(32109,p,rows,limit=4,easycon=True,indexed=False))
            self.assertEqual(len(opts),4)
            for c in opts:
                t=c.timing
                self.assertGreaterEqual(t.f2,keyboard(p).saved_minimum(t.letter,t.extra))
        good=replace(prior,timing=replace(prior.timing,f2=256))
        self.assertEqual(search(32109,p,[good],limit=1,easycon=True)[0].timing,good.timing)

    def test_preserve_wrapped_order_and_gaps(self):
        values = [65535, 65500, 37, 36, 1098, 0, 65499, 1, 1]
        rows = [(2673+i, 410, 90+i, "long", i%4, v, i) for i,v in enumerate(values)]
        table = PathIndex(rows, ["long"], 90, ({2673:1}, {}))
        self.assertEqual(list(table.near(0)), [rows[i] for i in [0,1,3,5,7,8]])
        self.assertEqual(len(table.special), 1)
        with self.assertRaises(ValueError):
            PathIndex([(2974,420,108,"long",1,20,0)], ["long"], 90, ({},{}))

    def test_identity_controls_and_stable_ties(self):
        p = Player("A","male")
        for n,k in ((0,1),(65535,6),(54321,100)):
            self.assertEqual(search(n,p,limit=k), search(n,p,limit=k,indexed=False))
        old = Reading(p, Timing(2838,434,90), 12, "base",1200)
        changed = replace(old,source="head",timing=replace(old.timing,head="24/START/3"),actual=6)
        history = [old,changed,replace(old,source="female",player=replace(p,gender="female"))]
        self.assertEqual(search(15,p,history),search(15,p,history,indexed=False))
        self.assertEqual(search(15,p,history),search(15,p,history[:2]))
        self.assertEqual(search(15,p),search(15,p,indexed=False))

    def test_name_and_coverage_fallback(self):
        p = Player("Ab2","female")
        self.assertEqual(search(26731,p,limit=8), search(26731,p,indexed=False,limit=8))
        with self.assertRaises(ValueError):
            search(65536,p)
