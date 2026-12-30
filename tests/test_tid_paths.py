"""Portable regression. No physical input, private receipts or filesystem caches."""
from dataclasses import replace
import unittest

from automation.tid_inverse.path_index import PathIndex
from automation.tid_inverse.search import search
from automation.tid_inverse.timing import Player, Timing, Reading


class TestIndex(unittest.TestCase):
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
