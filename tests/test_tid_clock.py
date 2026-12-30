"""Offline report compilation tests. No ports, timers or camera needed."""
from dataclasses import asdict, replace
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from automation.tid_inverse.timing import Player, Timing
from tools.tid_clock.compile_plan import compile_edges, packet, presses, verified_round
from tools.tid_clock.score_trace import score
from tools.tid_clock.native import UP, REST, probe_plan, name_block, Engine


class ClockTests(unittest.TestCase):
    def test_probe_is_only_dpad_up_and_release(self):
        plan = probe_plan()
        self.assertEqual(len(plan), 130)
        self.assertEqual(REST, packet(None))
        self.assertEqual([r for _,r in plan], [UP, REST]*65)
        self.assertTrue(all(t1-t0==50000 for (t0,_),(t1,_) in zip(plan[2:],plan[3:])))
        for n in (0,True,129):
            with self.assertRaises(ValueError):
                probe_plan(n)
    def setUp(self):
        self.p = Player("AC", "female")
        self.t = Timing(2819, 267, 90, "start", 1, op=32363)

    def test_absolute_edges_and_paired_releases(self):
        events = compile_edges(self.p, self.t)
        self.assertEqual(events[0], (32363000, packet("PLUS")))
        self.assertEqual(events[1], (35363000, packet(None)))
        self.assertEqual(events[2], (38113000, packet("DOWN")))
        self.assertEqual(events[4 + 52 * 2][1], packet("DOWN"))
        self.assertEqual(events[114], (94113000, packet("A")))
        self.assertEqual(events[4 + 52 * 2 + 2][1], packet("A"))
        self.assertTrue(all(a[0] < b[0] for a, b in zip(events, events[1:])))
        self.assertTrue(all(len(b) == 8 and (b == packet(None)) == bool(i % 2)
                            for i, (_, b) in enumerate(events)))
        self.assertEqual(events[0][1].hex(), "0100010804020180")
        self.assertEqual(events[-1][1].hex(), "0000010804020180")

    def test_submillisecond_changes_preserve_widths(self):
        t = replace(self.t, head="hold24", tail="24/A/2")
        events = compile_edges(self.p, t)
        shifted = compile_edges(self.p, t, op_us=11, begin_us=-25, end_us=67)
        self.assertEqual([n - old for (n, _), (old, _) in zip(shifted, events)],
                         [11] * 114 + [-14] * (len(events) - 118) + [53] * 4)
        self.assertEqual([b for _, b in events], [b for _, b in shifted])
        self.assertEqual(shifted[115][0] - shifted[114][0], 400000)
        self.assertEqual(shifted[-1][0] - shifted[-2][0], 33000)

    def test_reject_bad_commands(self):
        for value in [True, 0.5, 1000, -1000]:
            with self.assertRaises(ValueError):
                compile_edges(self.p, self.t, begin_us=value)
        with self.assertRaises(ValueError):
            packet("HOME")
        with self.assertRaises(ValueError):
            compile_edges(Player("A", "male", reference=True), self.t)

    def test_score_rejects_incomplete_or_shifted_receipts(self):
        plan = compile_edges(self.p, self.t)[:4]
        rows = [dict(edge=i, freq=10_000_000, guard=2000, due=10 * us,
                     wake=10 * us - 5000, enter=10 * us + 10, exit=10 * us + 12,
                     hex=data.hex()) for i, (us, data) in enumerate(plan)]
        for key in ("wake", "enter", "exit"):
            rows[1][key] += 70_000
        stats = score(plan, rows)
        self.assertEqual(stats["wake_over_6ms"], 1)
        self.assertEqual(stats["p99_width_error_us"], 7000)
        with self.assertRaises(ValueError):
            score(plan, rows[:-1])
        for key, v in (("due", 10000), ("edge", 0), ("freq", 123), ("enter", 1), ("hex", "")):
            bad = rows.copy()
            bad[1] = dict(bad[1], **{key: v})
            with self.assertRaises(ValueError):
                score(plan, bad)

    def test_frozen_plan_drift(self):
        trial = dict(name="AC", gender="female", device="ns1-fr-en", schedule=asdict(self.t),
                     profile="fr_en_ns1_retail", seed=None, inverse_version=1, card_loop={"rounds": 1})
        req = dict(op_fixed_delay=30600, op_correction=-28, op_target_frame=3888, nx_model=1,
                   f2_fixed_delay=4250, f2_target_frame=534)
        plan = dict(tid_finder_trial=trial, tid_request=req, tid_no_save_bootstrap=False)
        markers = ["# FinderBoot $Finder启动 0 A 50", "$OP目标帧 = 3888", "$OP脚本固定延迟 = 30600",
                   "$OP修正 = -28", "$Finder取名 = $Finder标题 + 61750", "$末段修正 = 0"]
        markers += [f"# {kind} " + "$" + f"{tag} {at} {button} {width}"
                    for kind, tag, at, button, width in presses(self.p, self.t)]
        with TemporaryDirectory() as tmp:
            project = Path(tmp)
            src = ("\n".join(markers) + "\n").encode("utf8")
            plan["main_sha256"] = hashlib.sha256(src).hexdigest()
            (project / "main.ecs").write_bytes(src)

            def load():
                (project / "plan.json").write_text(json.dumps(plan), encoding="utf8")
                return verified_round(project)

            self.assertEqual(load(), (self.p, self.t))
            naming = name_block(project)
            full = compile_edges(self.p,self.t)
            self.assertEqual(naming,[(at-full[114][0],pkt) for at,pkt in full[114:]])
            with self.assertRaises(ValueError):
                Engine.name(None, None, project, origin=1, entry_us=50000, gate=lambda:False)
            for d, k, value in ((plan, "tid_no_save_bootstrap", True), (req, "nx_model", 2),
                                (req, "f2_fixed_delay", 4200), (req, "f2_target_frame", 520),
                                (trial["schedule"], "f2", 255),
                                (trial["schedule"], "op", 32364), (trial, "gender", "male"),
                                (trial["card_loop"], "rounds", 2), (trial, "seed", 0)):
                before, d[k] = d[k], value
                with self.assertRaises(ValueError):
                    load()
                d[k] = before
            (project / "main.ecs").write_bytes(src + b"\n")
            with self.assertRaises(ValueError):
                load()
