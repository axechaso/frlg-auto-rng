import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from dataclasses import asdict,replace
from unittest.mock import patch

from automation.tid_inverse.timing import (CODES, Player, Reading, Timing, keyboard, number,
                                           page_jump, signed)
from automation.tid_inverse.model import public_model, seed_delta, snapshot
from automation.tid_inverse.evaluate import report
from automation.tid_inverse.search import search, effect_table, coverage, _rectangles, _neighbor
from automation.tid_inverse.plan import keys, describe


class Inverse(unittest.TestCase):
    def setUp(self):
        self.p = Player("A", "male")
        self.t = Timing(2838, 434, 90)
        self.model = public_model()

    def test_partner_title_seed_differences(self):
        # Reference machine, male A. Hold the whole route fixed except for
        # the title input. The reference draw offset is specific to that run.
        for f1, f2, before, after_seed, after in (
            (2902, 398, 44595, 0x2CCD, 44783),
            (2948, 352, 52683, 0x2CCC, 52573),
            (2942, 416, 2356, 0x2CCD, 2350),
        ):
            with self.subTest(f1=f1, f2=f2, seed=after_seed):
                baseline = seed_delta(f1, 0x2CD5, "male", 1240)
                delta = seed_delta(f1, after_seed, "male", 1240) - baseline
                self.assertEqual((before + delta) % 65536, after)

    def test_numbers(self):
        for raw,value in (("0",0),("00015",15),("65535",65535),(9,9)):
            self.assertEqual(number(raw),value)
        for bad in (None,"+12",1.2,True,-1,"000001","１","65536",""):
            with self.assertRaises(ValueError):
                number(bad)
        self.assertEqual(signed(0-65535),1)
        self.assertEqual(signed(65535-0),-1)
        self.assertEqual(signed(32768),-32768)

    def test_curve_and_cohort_separation(self):
        self.assertEqual((len(self.model.s),len(self.model.h),len(self.model.ms),len(self.model.mh)),
                         (301,300,136,136))
        self.assertEqual(len(self.model.records),551)
        with patch("automation.tid_inverse.model.snapshot",side_effect=AssertionError("no validation during solve")):
            self.model.estimate(self.p,self.t)
        r=report()
        self.assertEqual(r["controls"]["n"],16)
        self.assertEqual(r["controls"]["exact"],16)
        self.assertEqual(sum(r["controls"]["rejected"].values()),128)
        self.assertEqual(r["neutral"]["n"],165)
        self.assertEqual(r["neutral"]["exact"],114)
        self.assertEqual(r["fifth"]["curve_only"]["exact"],1)
        self.assertEqual(r["fifth"]["with_tables"]["exact"],4)
        self.assertEqual(r["fifth"]["with_tables"]["max_abs"],26)
        self.assertEqual(len(snapshot("cohort")),14)

    def test_seed_delta(self):
        for gender,x,expected in (("male",2838,[78,40]),("male",2833,[28,0]),
                                  ("female",2783,[-178,-168]),("female",2983,[84,0])):
            old=seed_delta(x,0x2CEE,gender,1239)
            self.assertEqual([seed_delta(x,s,gender,1239)-old for s in (0x2CDA,0x2CDB)],expected)
        self.assertNotEqual(seed_delta(2838,0x2CEE,"male",1239),seed_delta(2838,0x2CEE,"male",1240))
        other=Player("A","male",reference=True)
        self.assertEqual(len(other.seeds),5)
        with self.assertRaises(ValueError):
            keys(other,self.t)
        with self.assertRaises(ValueError):
            replace(self.t,mode="late105").validate(self.p)

    def test_identity_and_edges(self):
        for bad in ("","  ","12345678","A\n","A;B","宝"):
            with self.assertRaises(ValueError):
                Player(bad,"female")
        for nm in [*CODES.keys(),"Abcde","0zZ0zZ0","A B","Zy9","A123456"]:
            if not nm.strip():
                continue
            p=Player(nm,"female")
            kb=keyboard(p)
            t=Timing(2673,kb.minimum(kb.first),kb.first)
            first,nav,last=keys(p,t)
            self.assertEqual(sum(k=="A" for _,k,_ in nav),len(nm))
            self.assertEqual(sum(k=="MINUS" for _,k,_ in nav),kb.pages)
            self.assertGreaterEqual(nav[0][0],1200)
            self.assertEqual(nav[-1][1],"PLUS")
            self.assertGreaterEqual(last[0][0]-nav[-1][0],800)
        self.assertEqual(keyboard(Player("Abcde","female")).pages,1)
        self.assertEqual([page_jump(511,s) for s in range(4)],[0,0,1972,0])
        for t in [replace(self.t,f1=2600),replace(self.t,head="HOME"),replace(self.t,end=9),
                  replace(self.t,extra=4),replace(self.t,letter=120),replace(self.t,f2=99)]:
            with self.assertRaises(ValueError):
                keys(self.p,t)

    def test_recombination_and_history_boundaries(self):
        row=Reading(self.p,self.t,20,"b0",1200)
        e=replace(row,timing=replace(self.t,head="24/START/3"),actual=14,source="b1")
        h=replace(row,timing=replace(self.t,tail="24/START/3"),actual=27,source="b2")
        self.assertEqual(len(effect_table([row,e,h])),2)
        c=search(21,self.p,[row,e,h])[0]
        self.assertEqual((c.timing.head,c.timing.tail,c.predicted),("24/START/3","24/START/3",21))
        self.assertEqual(c.origin,"card_contrast")
        self.assertEqual(len(effect_table([row,replace(e,home=1250)])),0)
        self.assertFalse(effect_table([row,e,replace(e,actual=12,source="jitter")]))
        for p in (Player("B","male"),Player("A","female"),Player("A","male","another")):
            self.assertFalse(effect_table([row,replace(e,player=p)]))
        with self.assertRaises(ValueError):
            search(20,self.p,[row,row])

    def test_rectangle(self):
        p=self.p
        rows=[Reading(p,Timing(x,y-x,90),v,str(k))
              for k,(x,y,v) in enumerate([(2800,3210,23),(2800,3270,45),(2808,3210,65531)])]
        c,=list(_rectangles(17,p,rows))
        self.assertEqual((c.predicted,c.timing.f1,c.timing.f2),(17,2808,462))
        rows[-1]=replace(rows[-1],home=1300)
        self.assertFalse(list(_rectangles(17,p,rows)))

    def test_adjacent_inference_not_ticks_as_ms(self):
        t=Timing(2761,511,90)
        p=Player("Abc","female")
        act=self.model.estimate(p,replace(t,f2=510)).value
        target=self.model.estimate(p,t).value
        c=list(_neighbor(target,p,Reading(p,t,act,"a"),self.model))[0]
        self.assertEqual((c.origin,c.timing.end,c.timing.begin),("adjacent_hypothesis",7,0))
        self.assertIsNone(describe(p,target,c)["observed_seed"])

    def test_nearest_and_paired(self):
        p=Player("0zZ0zZ0","male")
        target=65535
        reading=Reading(p,Timing(2782,1063,151,mode="short"),target,"old")
        plan=search(target,p,[reading])[0]
        self.assertEqual(plan.origin,"previous_card")
        changed=replace(reading,source="new",actual=5)
        result=search(target,p,[reading,changed])
        self.assertTrue(result)
        self.assertFalse(any(c.origin=="previous_card" for c in result))
        self.assertIsNone(describe(p,target,result[0])["observed_seed"])

    def test_coverage(self):
        c=coverage(self.p)
        self.assertGreater(c["distinct"],c["without_extra"])
        self.assertGreater(c["without_extra"],c["nominal_single"])
        self.assertEqual(c["worst_nearest"],1)

    def test_plan_and_model_consistency(self):
        p=Player("Rain","female")
        opts=search("00000",p)
        self.assertTrue(opts)
        for candidate in opts:
            plan=describe(p,0,candidate)
            self.assertEqual(plan["target"],"00000")
            self.assertFalse(plan["verified_run"])
            self.assertEqual(int(plan["estimated"]),self.model.estimate(p,candidate.timing).value)

    def test_portable_feedback_rejects_mismatch(self):
        from automation.tid_inverse.feedback import read_cards
        row=dict(name="A",gender="male",device=self.p.device,timing=asdict(self.t),source="one",
                 reads=["65535","65535"],visual=dict(name="A",gender="male",card="65535"),
                 settings_ok=True,timing_ok=True,complete=True,home_ms=1200)
        with TemporaryDirectory() as tmp:
            file=Path(tmp)/"cards.jsonl"
            file.write_text(json.dumps(row))
            self.assertEqual(read_cards(file)[0].actual,65535)
            for change in [dict(simulation_only=True),dict(reads=["00000","65535"]),
                           dict(gender="female"),dict(timing_ok=False),dict(complete=False)]:
                file.write_text(json.dumps(dict(row,**change)))
                with self.assertRaises(ValueError):
                    read_cards(file)


if __name__=="__main__":
    unittest.main()
