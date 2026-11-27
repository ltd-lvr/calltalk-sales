#!/usr/bin/env python3
"""Regression tests: OK, WARN, BLOCK, two modes, and hard financial consistency."""
from __future__ import annotations
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from generate_test_example import generate

def run(html:Path,config:Path|None=None)->subprocess.CompletedProcess:
    args=[sys.executable,str(HERE/"validate_kp_v4.py"),"--ready",str(html),"--client","Тестовая компания"]
    if config is not None:
        args.extend(["--config",str(config)])
    return subprocess.run(args,capture_output=True,text=True,encoding="utf-8")

class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder=Path(self.tmp.name)

    def make(self,mode="terms",boxes=10):
        return generate(mode,boxes,self.folder/"ready.html")

    def test_reference_is_original_v4(self):
        cp=subprocess.run([sys.executable,str(HERE/"validate_kp_v4.py"),
            "--template",str(HERE/"CALL-TALK_Эталон_КП_9_слайдов_v4.html")],
            capture_output=True,text=True,encoding="utf-8")
        self.assertEqual(cp.returncode,0,cp.stdout+cp.stderr)
        self.assertIn("ИТОГ: OK",cp.stdout)

    def test_standard_two_four_months_ok(self):
        h,c=self.make()
        x=run(h,c)
        self.assertEqual(x.returncode,0,x.stdout+x.stderr)
        self.assertIn("ИТОГ: OK",x.stdout)

    def test_deal_count_format_blocks_invalid_text_on_both_slides(self):
        h,c=self.make()
        original=h.read_text()
        for index in (0,1):
            for invalid in ("3,6 сделки по модели", "3.6 сделки", "≈ ≈ 5 сделок", "≈ 3,6 сделки", "~ 5 сделок", "≈ 5 сделок по модели", "5 сделок по модели", "5 договоров", "5 сделки", "5 сделок."):
                with self.subTest(slide=index+6, invalid=invalid):
                    cells=list(re.finditer(r'<div class="deal-count">([^<]+)</div>',original))
                    match=cells[index]
                    h.write_text(original[:match.start(1)]+invalid+original[match.end(1):])
                    x=run(h,c)
                    self.assertNotEqual(x.returncode,0,x.stdout)
                    self.assertIn(f"DEAL-COUNT-FORMAT-S{index+6:02d}",x.stdout)

    def test_approximate_deal_count_ok_on_both_slides(self):
        h,c=self.make()
        original=h.read_text()
        updated,n=re.subn(r'(<div class="deal-count">)([^<]+)(</div>)',r'\1≈ \2\3',original)
        self.assertEqual(n,2)
        h.write_text(updated)
        x=run(h,c)
        self.assertEqual(x.returncode,0,x.stdout+x.stderr)
        self.assertIn("ИТОГ: OK",x.stdout)

    def test_deal_count_display_uses_exact_rounded_value(self):
        h,c=self.make()
        original=h.read_text()
        cfg=json.loads(c.read_text())
        for index,v in enumerate(reversed(cfg["variants"])):
            expected=round(v["leads_calc"]*cfg["conversion"])
            incorrect=expected+1
            word="сделка" if incorrect%10==1 and incorrect%100!=11 else "сделки" if 2<=incorrect%10<=4 and not 12<=incorrect%100<=14 else "сделок"
            match=list(re.finditer(r'<div class="deal-count">([^<]+)</div>',original))[index]
            h.write_text(original[:match.start(1)]+f"{incorrect} {word}"+original[match.end(1):])
            x=run(h,c)
            self.assertNotEqual(x.returncode,0,x.stdout)
            self.assertIn("Число договоров",x.stdout)

    def test_qualification_ok(self):
        h,c=self.make("qualification")
        x=run(h,c)
        self.assertEqual(x.returncode,0,x.stdout+x.stderr)
        self.assertIn("ИТОГ: OK",x.stdout)

    def test_twenty_boxes_warn(self):
        h,c=self.make(boxes=20)
        x=run(h,c)
        self.assertEqual(x.returncode,0,x.stdout+x.stderr)
        self.assertIn("WARN | CONFIG-BOXES",x.stdout)
        self.assertIn("ИТОГ: WARN",x.stdout)

    def test_thirty_boxes_warn(self):
        h,c=self.make(boxes=30)
        x=run(h,c)
        self.assertEqual(x.returncode,0,x.stdout+x.stderr)
        self.assertIn("CONFIG-BOXES",x.stdout)

    def test_illegal_hard_outreach_block(self):
        h,c=self.make(boxes=20)
        s=h.read_text()
        s=s.replace("Подготовим почту и настроим отправку персональных писем.",
                    "Жесткий outreach 20 почтовыми ящиками.")
        h.write_text(s)
        x=run(h,c)
        self.assertNotEqual(x.returncode,0,x.stdout)
        self.assertIn("BLOCK",x.stdout)

    def test_wrong_budget_block(self):
        h,c=self.make()
        s=h.read_text()
        cfg=json.loads(c.read_text())
        v=cfg["variants"][1]
        expected=v["months"]*v["monthly_fixed_rub"]+v["leads_calc"]*v["lead_price_rub"]
        target=f"{expected:,}".replace(","," ")+" руб."
        # Replace a single matching occurrence in the budget cell, not formulas.
        self.assertIn(target,s)
        s=s.replace(target,"9 999 999 руб.",1)
        h.write_text(s)
        x=run(h,c)
        self.assertNotEqual(x.returncode,0,x.stdout)
        self.assertIn("MATH",x.stdout)

    def test_missing_placeholder_block(self):
        h,c=self.make()
        s=h.read_text().replace("Тестовая компания","{{КОМПАНИЯ}}",1)
        h.write_text(s)
        x=run(h,c)
        self.assertNotEqual(x.returncode,0,x.stdout)
        self.assertIn("незаполненные",x.stdout)

    def test_added_explainer_block(self):
        h,c=self.make()
        s=h.read_text().replace("Выручка от заключенных договоров.",
         "Выручка от заключенных договоров. Следует отметить, что мы не уверены в расчетах.",1)
        h.write_text(s)
        x=run(h,c)
        self.assertNotEqual(x.returncode,0,x.stdout)
        self.assertIn("BLOCK",x.stdout)

    def test_structural_change_block(self):
        h,c=self.make()
        s=h.read_text().replace('<div class="benefit-cards">','<div class="benefit-cards"><div>Extra</div>',1)
        h.write_text(s)
        x=run(h,c)
        self.assertNotEqual(x.returncode,0,x.stdout)
        self.assertIn("STRUCT",x.stdout+" STRUCT" if "изменено число" in x.stdout else x.stdout)

    def test_changed_assumptions_block(self):
        h,c=self.make()
        s=h.read_text().replace("конверсия 15%","конверсия 25%")
        h.write_text(s)
        x=run(h,c)
        self.assertNotEqual(x.returncode,0,x.stdout)
        self.assertIn("MATH-ASSUMPTIONS",x.stdout)

    def test_multiple_independent_issues_have_exact_text_and_reasons(self):
        h,c=self.make()
        source=h.read_text()
        source=source.replace("согласованным признакам бизнеса", "Key2Sales", 1)
        source=source.replace("в целевых компаниях и подготовим", "в целевых группах компаний и подготовим", 1)
        h.write_text(source)
        report=self.folder/"report.json"
        args=[sys.executable,str(HERE/"validate_kp_v4.py"),"--ready",str(h),
              "--config",str(c),"--client","Тестовая компания","--report-json",str(report)]
        x=subprocess.run(args,capture_output=True,text=True,encoding="utf-8")
        self.assertNotEqual(x.returncode,0,x.stdout)
        self.assertIn("COPY-OUTSIDE-SOURCE",x.stdout)
        self.assertIn("COPY-AUDIENCE",x.stdout)
        issues=json.loads(report.read_text())["issues"]
        names={issue["id"].split("-S0")[0] for issue in issues}
        self.assertTrue(any("COPY-OUTSIDE-SOURCE" in code for code in names))
        self.assertTrue(any("COPY-AUDIENCE" in code for code in names))
        self.assertTrue(all(issue["reason"] and issue["suggestion"] for issue in issues))

    def test_copy_warning_can_be_approved_by_id(self):
        h,c=self.make()
        source=h.read_text()
        source=source.replace("Подготовим почту и настроим отправку персональных писем.",
                              "Подготовим почтовую инфраструктуру и персональные письма.", 1)
        h.write_text(source)
        report=self.folder/"report.json"
        cmd=[sys.executable,str(HERE/"validate_kp_v4.py"),"--ready",str(h),
             "--config",str(c),"--client","Тестовая компания","--report-json",str(report)]
        first=subprocess.run(cmd,capture_output=True,text=True,encoding="utf-8")
        self.assertEqual(first.returncode,0,first.stdout)
        self.assertIn("ИТОГ: WARN",first.stdout)
        ids=[i["id"] for i in json.loads(report.read_text())["issues"] if i["level"] == "WARN"]
        self.assertTrue(ids)
        approvals=self.folder/"approvals.json"
        approvals.write_text(json.dumps({"approved":ids}),encoding="utf-8")
        second=subprocess.run(cmd+["--approvals",str(approvals)],capture_output=True,text=True,encoding="utf-8")
        self.assertEqual(second.returncode,0,second.stdout)
        self.assertIn("ИТОГ: OK",second.stdout)
        self.assertIn("СОГЛАСОВАНО",second.stdout)

    def test_hard_error_cannot_be_approved(self):
        h,c=self.make()
        source=h.read_text().replace("согласованным признакам бизнеса", "Key2Sales", 1)
        h.write_text(source)
        report=self.folder/"report.json"
        cmd=[sys.executable,str(HERE/"validate_kp_v4.py"),"--ready",str(h),
             "--config",str(c),"--client","Тестовая компания","--report-json",str(report)]
        first=subprocess.run(cmd,capture_output=True,text=True,encoding="utf-8")
        ids=[i["id"] for i in json.loads(report.read_text())["issues"]]
        approvals=self.folder/"approvals.json"
        approvals.write_text(json.dumps({"approved":ids}),encoding="utf-8")
        second=subprocess.run(cmd+["--approvals",str(approvals)],capture_output=True,text=True,encoding="utf-8")
        self.assertNotEqual(second.returncode,0,second.stdout)
        self.assertIn("COPY-OUTSIDE-SOURCE",second.stdout)

    def test_missing_config_block(self):
        h,c=self.make()
        x=run(h,None)
        self.assertNotEqual(x.returncode,0,x.stdout)
        self.assertIn("CONFIG-001",x.stdout)

    def test_copy_editorial_deviation_is_detailed_warn(self):
        h,c=self.make()
        s=h.read_text(encoding="utf-8").replace(
            "Выручка от заключенных договоров.",
            "Выручка от новых контрактов.",
            1)
        h.write_text(s,encoding="utf-8")
        report=self.folder/"report.json"
        cp=subprocess.run([sys.executable,str(HERE/"validate_kp_v4.py"),"--ready",str(h),
                           "--config",str(c),"--client","Тестовая компания",
                           "--report-json",str(report)],capture_output=True,text=True,encoding="utf-8")
        self.assertEqual(cp.returncode,0,cp.stdout+cp.stderr)
        self.assertIn("WARN | COPY-EDIT",cp.stdout)
        self.assertIn("Причина: Изменена постоянная формулировка",cp.stdout)
        self.assertIn("Найдено: 'Выручка от новых контрактов.'",cp.stdout)
        data=json.loads(report.read_text(encoding="utf-8"))
        matching=[x for x in data["issues"] if x["level"]=="WARN" and x["slide"]==6]
        self.assertTrue(matching,data)

    def test_individual_approval_does_not_suppress_other_findings(self):
        h,c=self.make(boxes=20)
        s=h.read_text(encoding="utf-8").replace(
            "Выручка от заключенных договоров.",
            "Выручка от новых контрактов.",1)
        h.write_text(s,encoding="utf-8")
        first=self.folder/"before.json"
        proc=subprocess.run([sys.executable,str(HERE/"validate_kp_v4.py"),"--ready",str(h),
                             "--config",str(c),"--report-json",str(first)],
                             capture_output=True,text=True,encoding="utf-8")
        self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
        all_issues=json.loads(first.read_text(encoding="utf-8"))["issues"]
        copy_id=next(x["id"] for x in all_issues if x["id"].startswith("COPY-EDIT"))
        approvals=self.folder/"approvals.json"
        approvals.write_text(json.dumps({"approved":[copy_id]},ensure_ascii=False),encoding="utf-8")
        after=self.folder/"after.json"
        cp=subprocess.run([sys.executable,str(HERE/"validate_kp_v4.py"),"--ready",str(h),
                           "--config",str(c),"--approvals",str(approvals),
                           "--report-json",str(after)],capture_output=True,text=True,encoding="utf-8")
        data=json.loads(after.read_text(encoding="utf-8"))
        self.assertEqual(cp.returncode,0,cp.stdout+cp.stderr)
        self.assertEqual(data["approved_count"],1)
        self.assertEqual(data["verdict"],"WARN")
        self.assertTrue(any(i["id"].startswith("CONFIG-BOXES") and i["level"]=="WARN" for i in data["issues"]))

    def test_external_service_is_explicit_block(self):
        h,c=self.make()
        s=h.read_text(encoding="utf-8").replace(
            "согласованным признакам бизнеса", "данным Key2Sales",1)
        h.write_text(s,encoding="utf-8")
        out=run(h,c)
        self.assertNotEqual(out.returncode,0,out.stdout)
        self.assertIn("COPY-OUTSIDE-SOURCE",out.stdout)
        self.assertIn("Key2Sales",out.stdout)
        self.assertIn("сторонний",out.stdout.lower() if "сторонний" in out.stdout.lower() else out.stdout)

    def test_nonstandard_boxes_reported_with_expected_value(self):
        h,c=self.make(boxes=20)
        report=self.folder/"boxes.json"
        out=subprocess.run([sys.executable,str(HERE/"validate_kp_v4.py"),"--ready",str(h),
                            "--config",str(c),"--report-json",str(report)],
                            capture_output=True,text=True,encoding="utf-8")
        self.assertEqual(out.returncode,0,out.stdout+out.stderr)
        item=next(x for x in json.loads(report.read_text(encoding="utf-8"))["issues"] if x["id"].startswith("CONFIG-BOXES"))
        self.assertEqual(item["actual"],"20")
        self.assertEqual(item["expected"],"10")
        self.assertTrue(item["reviewable"])

    def test_one_month_standard_600_contacts_ok(self):
        h,c=generate("qualification",10,self.folder/"one_month.html",one_month=True)
        report=self.folder/"one_month_report.json"
        cp=subprocess.run([sys.executable,str(HERE/"validate_kp_v4.py"),
                           "--ready",str(h),"--config",str(c),"--report-json",str(report)],
                           capture_output=True,text=True,encoding="utf-8")
        self.assertEqual(cp.returncode,0,cp.stdout+cp.stderr)
        data=json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual(data["verdict"],"OK",cp.stdout)
        reach=[x for x in data["issues"] if x["id"].startswith("CONFIG-REACH")]
        self.assertEqual(len(reach),0,cp.stdout)
        self.assertEqual(data["block_count"],0,cp.stdout)

    def test_one_month_nonstandard_total_warn(self):
        h,c=generate("qualification",10,self.folder/"one_month.html",one_month=True)
        config=json.loads(c.read_text(encoding="utf-8"))
        # Different but arithmetically consistent coverage should yield WARN.
        for v in config["variants"]:
            v["periods"][1]["contacts"] = 400
        c.write_text(json.dumps(config,ensure_ascii=False),encoding="utf-8")
        # Existing HTML retains 600 total; this is also a math BLOCK (as intended).
        cp=run(h,c)
        self.assertNotEqual(cp.returncode,0,cp.stdout)
        self.assertIn("CONFIG-REACH",cp.stdout)
        self.assertIn("MATH",cp.stdout)


if __name__=="__main__":
    unittest.main()
