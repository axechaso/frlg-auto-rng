import unittest
from dataclasses import replace
from unittest.mock import patch

from automation.tid_inverse import title_seeds as seeds
from automation.tid_inverse.model import public_model
from automation.tid_inverse.search import search
from automation.tid_inverse.slips import (Hypothesis, _correction, corrections,
                                          describe_slips, explain, fine_probe)
from automation.tid_inverse.timing import Player, Reading, Timing, signed


class IsolatedInterval(unittest.TestCase):
    def setUp(self):
        self.p = Player("Abc", "female")
        self.t = Timing(2761,511,90)
        self.model = public_model()
        self.goal = self.model.estimate(self.p,self.t).value
        self.hit = Reading(self.p,self.t,self.goal,"target",1200)

    def miss(self, delta):
        value = self.model.estimate(self.p,replace(self.t,f2=self.t.f2+delta)).value
        return replace(self.hit, source="latest", actual=value)

    def test_one_repeat_in_both_directions(self):
        for d in (-1,1):
            miss = self.miss(d)
            rows = [self.hit,miss]
            top = search(self.goal,self.p,rows,limit=1)[0]
            self.assertEqual((top.timing,top.predicted,top.origin),
                             (self.t,self.goal,"isolated_interval_recheck"))
            self.assertEqual(top.evidence[-1][1],d)
            self.assertEqual(top,search(self.goal,self.p,rows,limit=1,indexed=False)[0])
            self.assertNotIn(self.t,[c.timing for c in search(
                self.goal,self.p,rows+[replace(miss,source="again")])])

    def test_require_same_identity_clock_and_reliable_evidence(self):
        from automation.tid_inverse.slips import isolated_retry
        a,b = self.hit,self.miss(-1)
        for rows in ([b], [a,replace(b,home=1500)], [replace(a,home=0),replace(b,home=0)],
                     [a,replace(b,player=replace(self.p,gender="male"))],
                     [a,replace(b,timing=replace(self.t,end=2))],
                     [a,replace(b,actual=(self.goal+3)%65536)], [a,self.miss(2)]):
            self.assertFalse(list(isolated_retry(self.goal,rows,self.model)))
        ambiguous = (Hypothesis(0,0,-1,0,0,.89),Hypothesis(0,1,0,0,0,.11))
        with patch("automation.tid_inverse.slips.explain",
                   side_effect=[explain(a,self.model),ambiguous]):
            self.assertFalse(list(isolated_retry(self.goal,[a,b],self.model)))
        other_clock = [a, replace(b,home=1500,timing=replace(self.t,end=2))]
        self.assertFalse(any(c.origin=="previous_card" for c in search(self.goal,self.p,other_clock)))


class Titles(unittest.TestCase):
    def test_local_alignment(self):
        self.assertEqual([seeds.local_seed(x, 1835) for x in ('short','long','start')],
                         [0x2CDA,0x2CEE,0x2CDB])
        self.assertEqual([seeds.local_seed(x, 1836) for x in ('short','long','start')],
                         [0x75F5,0x7604,0x75F6])
        self.assertEqual(seeds.local_seed('long',1834),0xE475)
        self.assertEqual(seeds.local_seed('short',1834),0xE46C)
        self.assertEqual(seeds.local_seed('start',1837),0x9520)
        with self.assertRaises(ValueError):
            seeds.lookup('firered',1,'tap',-1)
        with self.assertRaises(ValueError):
            seeds.lookup('firered',1,'tap',10000)
        self.assertNotEqual(seeds.lookup('firered',1,'held',110,'Stereo'),
                            seeds.local_seed('long',1835))

    def test_missing_and_zero_are_distinct(self):
        self.assertIsNone(seeds.lookup("leafgreen",40,"tap",0))
        self.assertEqual(seeds.lookup("leafgreen",40,"tap",0,"Mono","L=A","START"),0)
        self.assertTrue(any(opt.get('second_button') for opt in seeds.ways('firered',0xBC)))
        for name in ("firered","leafgreen"):
            self.assertTrue(list(seeds.ways(name, 0)))

    def test_integrity(self):
        with patch.object(seeds, 'HASH', {'firered.txt':'bad'}):
            with self.assertRaises(ValueError):
                seeds._data('firered.txt')


class SlipTests(unittest.TestCase):
    def test_delayed_title_is_a_distinct_clock(self):
        from automation.tid_inverse.plan import describe,keys
        from automation.tid_inverse.slips import delay_probe
        from tools.tid_clock.compile_plan import compile_edges
        p = Player('Kc7','male')
        t = Timing(2694,635,103,"start",tail="24/START/3")
        home = Reading(p,t,41497,"old",1200)
        c, = list(delay_probe(41513,[home],self.model))
        late = c.timing
        self.assertEqual((c.origin,c.predicted),("delayed_title_probe",41513))
        self.assertEqual((late.op_fields(),late.title_delay,late.op),((4308,-20),210,35871))
        self.assertEqual(late.title_seeds(p)["long"],0x25CA)
        self.assertEqual(describe(p,41513,c)["conditional_seed"],"25CA")
        self.assertIsNone(describe(p,41513,c)["observed_seed"])
        self.assertEqual(keys(p,late),keys(p,t))
        old,new = compile_edges(p,t),compile_edges(p,late)
        self.assertEqual(new[2:],[(x+3500000,v) for x,v in old[2:]])
        self.assertEqual(self.model.estimate(p,late).value-self.model.estimate(p,t).value,16)
        self.assertEqual(replace(t,op=34121).op_fields(),(4098,-20))
        self.assertEqual(t.op_fields(),(3888,-20))
        for invalid in [32500,33000,34000,35000,36000]:
            with self.assertRaises(ValueError):
                replace(t,op=invalid).validate(p)
        with self.assertRaises(ValueError):
            late.validate(replace(p,device="other"))
        noise = replace(home,source="changed",actual=41493)
        self.assertFalse(list(delay_probe(41513,[home,noise],self.model)))

    def test_delayed_clock_replays_from_scoped_cards_only(self):
        from automation.tid_inverse.plan import describe, keys
        from automation.tid_inverse.slips import delay_alignment
        from tools.tid_clock.compile_plan import compile_edges
        p = Player("Kc7", "male")
        t = Timing(2694, 635, 103, "start", tail="24/START/3")
        base = Reading(p, t, 41497, "baseline", 1200)
        near = Reading(p, replace(t, mode="short", op=32367, tail="-"), 41748, "control", 1200)
        late = Reading(p, replace(t, mode="long", op=35871), 41759, "delayed", 1200)
        target = base.actual + 16
        c, = search(target, p, [base, near, late], limit=1)
        self.assertEqual((c.origin, c.predicted), ("delayed_clock_probe", target))
        self.assertEqual(c.timing, replace(late.timing, op=35863))
        self.assertEqual(keys(p, c.timing), keys(p, t))
        self.assertEqual(compile_edges(p, c.timing),
                         [(x-8000, v) for x,v in compile_edges(p, late.timing)])
        plan = describe(p, target, c)
        self.assertEqual((plan["op_target_frame"], plan["op_correction_ms"]), (4308, -28))
        self.assertIsNone(plan["observed_seed"])
        self.assertFalse(plan["verified_run"])
        for wrong in (replace(near, home=900), replace(near, actual=41000),
                      replace(near, player=replace(p, gender="female")),
                      replace(near, player=replace(p, device="other")),
                      replace(near, timing=replace(near.timing, end=2)),
                      replace(near, timing=replace(near.timing, letter=104))):
            self.assertFalse(list(delay_alignment(target, [base, wrong, late], self.model)))
        self.assertFalse(list(delay_alignment(target, [replace(base, home=900), near, late], self.model)))
        self.assertFalse(list(delay_alignment(target, [base, near, replace(late, timing=c.timing)], self.model)))

    def setUp(self):
        self.model = public_model()
        self.p = Player('A','male')
        self.t = Timing(2800,410,90)
        self.goal = self.model.estimate(self.p, self.t).value

    def test_coordinates_and_seed_assumptions(self):
        for dx,dy in ((0,0),(-1,-1),(1,1),(0,1),(-1,0)):
            actual = self.model.estimate(self.p,replace(self.t,f1=2800+dx,f2=410+dy-dx)).value
            row = Reading(self.p,self.t,actual,'test')
            a = explain(row,self.model)
            self.assertAlmostEqual(sum(o.weight for o in a),1)
            self.assertTrue(any((o.entry,o.ok,o.wait,o.title,o.error)==(dx,dy,dy-dx,0,0)
                                for o in a))
            self.assertEqual(describe_slips(row,self.model)['scope'],'conditional_only')
        self.assertEqual(explain(replace(row,player=Player('A','male','ns2-lg-en')),self.model),())
        self.assertEqual(signed(0-65535),1)

    def test_conflicting_cards_and_minimum_support(self):
        h = Hypothesis(0,1,1,0,0,1.)
        self.assertEqual(_correction([[h]],'entry'),0)
        self.assertEqual(_correction([[h],[replace(h,entry=-1)]],'entry'),0)
        self.assertEqual(_correction([[h],[h]],'entry'),-4)
        self.assertEqual(_correction([[h],[h]],'wait'),0)
        self.assertEqual(_correction([[replace(h,error=96)],[h]],'entry'),0)
        self.assertEqual(_correction([[replace(h,weight=.6),replace(h,entry=0,weight=.4)]]*3,'entry'),0)

    def test_correction_uses_relative_wait_and_separate_home(self):
        wrong=self.model.estimate(self.p,replace(self.t,f2=411)).value
        row=Reading(self.p,self.t,wrong,"first",1200)
        later=replace(row,source="second")
        self.assertFalse(list(corrections(self.goal,[row,replace(later,home=1250)],self.model)))
        options=list(corrections(self.goal,[row,later],self.model))
        self.assertTrue(any(x.timing==replace(self.t,end=-4) for x in options))
        self.assertFalse(any(x.timing.begin for x in options))
        ranked=search(self.goal,self.p,[row,later],limit=10)
        self.assertTrue(any(x.timing.end<0 for x in ranked))

    def test_fine_probe_never_invents_shift(self):
        old=Reading(self.p,self.t,self.goal,"n",1200)
        row=Reading(self.p,replace(self.t,head="24/START/3"),(self.goal-6)%65536,"h",1200)
        goal=(self.goal-7)%65536
        probe,=fine_probe(goal,[old,row],self.model)
        self.assertEqual(probe.predicted,row.actual)
        self.assertEqual(probe.timing,replace(row.timing,letter=91))
        self.assertFalse(list(fine_probe(goal,[replace(old,home=1250),row],self.model)))

    def test_bracket_is_interpolated_in_ms_not_card_units(self):
        def fake(dn, end, key):
            val = self.model.estimate(self.p, replace(self.t, f2=self.t.f2+dn)).value
            return Reading(self.p, replace(self.t, end=end), val, key, 1200)
        early, ontime, late = fake(-1,0,"a"), fake(0,3,"b"), fake(1,2,"c")
        opts = list(corrections((self.goal-1)%65536, [early,ontime,late], self.model))
        self.assertEqual(len(opts),1)
        choice = opts[0]
        self.assertEqual((choice.timing.end, choice.predicted, choice.origin),
                         (1,self.goal,"clock_bracket_probe"))
        self.assertFalse(list(corrections(self.goal, [early,replace(ontime,home=1250),late],self.model)))

    def test_navigation_probe_shifts_entire_name_but_not_confirmation(self):
        from automation.tid_inverse.plan import keys
        p = Player('Kc7','male')
        t = Timing(2739,337,103,'short',1)
        base = self.model.estimate(p,t).value
        anchor = Reading(p,t,base,'entry',1200)
        actual = Reading(p,replace(t,head='24/START/3'),(base-6)%65536,'control',1200)
        c, = fine_probe((base-7)%65536,[anchor,actual],self.model)
        x, nav, y = keys(p,actual.timing)
        a, shifted, b = keys(p,c.timing)
        self.assertEqual((x,y),(a,b))
        self.assertEqual([q[1:] for q in nav],[q[1:] for q in shifted])
        self.assertTrue(all(after[0]-old[0] in (16,17) for after,old in zip(shifted,nav)))

    def test_prompt_button_is_an_isolated_trial(self):
        from automation.tid_inverse.slips import open_key_probe
        from tools.tid_clock.compile_plan import compile_edges, packet
        row = Reading(self.p,self.t,self.goal,"rx",1200)
        goal=(self.goal+1)%65536
        c,=open_key_probe(goal,[row],self.model)
        self.assertEqual(c.predicted,row.actual)
        before=compile_edges(self.p,self.t)
        after=compile_edges(self.p,c.timing)
        self.assertEqual([(x[1],y[1]) for x,y in zip(before,after) if x!=y],
                         [(packet("A"),packet("B"))])
        with self.assertRaises(ValueError):
            c.timing.validate(replace(self.p,reference=True))
        self.assertFalse(list(open_key_probe(goal,[row,replace(row,timing=c.timing)],self.model)))


if __name__=="__main__":
    unittest.main()
