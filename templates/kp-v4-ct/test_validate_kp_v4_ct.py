"""Тесты валидатора нашего эталона КП V4 (1 кейс). Все данные синтетические, не для клиентов.

Запуск: python -m unittest -v test_validate_kp_v4_ct
"""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import assemble  # noqa: E402

REFERENCE = HERE / "CALL-TALK_Эталон_КП_9_слайдов_v4.html"
VALIDATOR = HERE / "validate_kp_v4.py"

CONFIG = {
    "client": "ТестКлиент", "mode": "terms", "boxes": 30, "touches": 3,
    "avg_check_rub": 600000, "conversion": 0.15, "margin": 0.15,
    "first_contacts": 1800, "monthly_contacts": 4500,
    "variants": [
        {"months": 3, "bonus_months": 0.75, "monthly_fixed_rub": 48000, "lead_price_rub": 2800,
         "leads_calc": 164, "guarantee_leads": 36,
         "periods": [{"contacts": 1800, "rate_low": 0.013333, "rate_high": 0.016667},
                     {"contacts": 12375, "rate_low": 0.011313, "rate_high": 0.013334}]},
        {"months": 2, "bonus_months": 0.5, "monthly_fixed_rub": 56000, "lead_price_rub": 2800,
         "leads_calc": 101, "guarantee_leads": 24,
         "periods": [{"contacts": 1800, "rate_low": 0.013333, "rate_high": 0.016667},
                     {"contacts": 6750, "rate_low": 0.011407, "rate_high": 0.013334}]},
    ],
}

FIELDS = {
    "ПРОДУКТ": "тестовую разработку", "РОЛИ_АДРЕСАТОВ": "ИТ-директоров", "КРИТЕРИИ_ОТБОРА": "размеру бизнеса",
    "СЕГМЕНТ_1": "Сегмент 1", "ЗАДАЧА_1": "Задача 1", "ОКВЭД_1": "62.01", "ЧИСЛО_1": "1000",
    "СЕГМЕНТ_2": "Сегмент 2", "ЗАДАЧА_2": "Задача 2", "ОКВЭД_2": "62.02", "ЧИСЛО_2": "2000",
    "СЕГМЕНТ_3": "Сегмент 3", "ЗАДАЧА_3": "Задача 3", "ОКВЭД_3": "62.03", "ЧИСЛО_3": "3000",
    "СЕГМЕНТ_4": "Сегмент 4", "ЗАДАЧА_4": "Задача 4", "ОКВЭД_4": "62.09", "ЧИСЛО_4": "4000",
    "СЕГМЕНТ_5": "Сегмент 5", "ЗАДАЧА_5": "Задача 5", "ОКВЭД_5": "63.11", "ЧИСЛО_5": "5000",
    "КЕЙС_ОТРАСЛЬ": "IT-разработка", "КЕЙС_НАЗВАНИЕ": "Заказная IT-разработка, чек от 1,5 млн р",
    "КЕЙС_ЗАДАЧА_И_АУДИТОРИЯ": "Искали заказчиков на интеграции и автоматизацию.",
    "КЕЙС_КОНТАКТЫ": "1 870", "КЕЙС_ПИСЬМА": "7 480",
    "КЕЙС_ПРЕДЛОЖЕНИЕ": "За 3 месяца привели 23 лида, из которых 2 закрылись в сделки.",
    "КЕЙС_ЛИДЫ": "23", "КЕЙС_СДЕЛКИ": "2", "КЕЙС_СРОК": "3 мес.",
    "ЗАГОЛОВОК_СРАВНЕНИЯ": "Условия сотрудничества и тарифы",
    "ОПИСАНИЕ_УСЛОВИЙ": "При оплате в декабре: +3 недели к основному тарифу, +2 недели к тестовому. Оплата теста: два платежа по 56 000 р.",
    "ВАРИАНТ_1_МЕТКА": "Основной тариф", "ВАРИАНТ_2_МЕТКА": "Тестовый тариф",
    "ВАРИАНТ_1_ТИП_ЛИДА": "Подтвержденный интерес", "ВАРИАНТ_2_ТИП_ЛИДА": "Подтвержденный интерес",
    "КРИТЕРИЙ_ОПЛАТЫ": "ЛПР подтвердил интерес.",
    "ВАРИАНТ_1_ЭКОНОМИКА_МЕТКА": "Основной тариф · 3 месяца + 3 недели",
    "ВАРИАНТ_2_ЭКОНОМИКА_МЕТКА": "Тестовый тариф · 2 месяца + 2 недели",
    "ВАРИАНТ_1_ЭКОНОМИКА_ЗАГОЛОВОК": "Экономика работы за 3 месяца + 3 недели",
    "ВАРИАНТ_2_ЭКОНОМИКА_ЗАГОЛОВОК": "Экономика работы за 2 месяца + 2 недели",
    "ЭКОНОМИКА_ИСХОДНЫЕ_ДАННЫЕ": "Средний чек 600 000 рублей · конверсия 15% · маржа 15%",
}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.html = assemble.render(REFERENCE.read_text(encoding="utf-8"), CONFIG, dict(FIELDS))

    def run_case(self, html=None, cfg=None, replace=()):
        html = html or self.html
        for a, b in replace:
            self.assertIn(a, html, a)
            html = html.replace(a, b)
        d = Path(tempfile.mkdtemp(dir=self.tmp))
        (d / "kp.html").write_text(html, encoding="utf-8")
        (d / "cfg.json").write_text(json.dumps(cfg or CONFIG, ensure_ascii=False), encoding="utf-8")
        subprocess.run([sys.executable, "-I", str(VALIDATOR), "--ready", str(d / "kp.html"), "--config", str(d / "cfg.json"),
                        "--report-json", str(d / "r.json")], capture_output=True, text=True)
        r = json.loads((d / "r.json").read_text(encoding="utf-8"))
        codes = [i["id"].rsplit("-S", 1)[0] for i in r["issues"] if i["level"] == "BLOCK"]
        codes += [x.split(" |")[0] for x in r["other_blocks"]]
        return r, codes


class CleanTests(Base):
    def test_template_ok(self):
        out = subprocess.run([sys.executable, "-I", str(VALIDATOR), "--template", str(REFERENCE)], capture_output=True, text=True)
        self.assertIn("ИТОГ: OK", out.stdout)

    def test_clean_has_no_block(self):
        r, codes = self.run_case()
        self.assertEqual(r["block_count"], 0, codes)
        ids = [i["id"] for i in r["issues"]]
        self.assertFalse(any(i.startswith("COPY-EDIT") for i in ids), ids)  # склонения сделок/лидов не WARN


class BannedTests(Base):
    def test_banned_phrases(self):
        for phrase in ["Экономика при гарантированном минимуме", "CPL при минимуме", "Работаем со средним бизнесом.",
                       "Кейс компании по разработке", "Привлекали заказчиков на интеграцию", "масштаб рассылки",
                       "Оплата осуществляется после", "4 500 целевых контактов в месяц со второго месяца",
                       "по модели", "Гарантия по договору: 36 лидов", "лучшие на рынке"]:
            with self.subTest(phrase=phrase):
                _, codes = self.run_case(replace=[("ЛПР подтвердил интерес.", phrase)])
                self.assertIn("COPY-BANNED", codes)

    def test_approx_exact(self):
        _, codes = self.run_case(replace=[("ЛПР подтвердил интерес.", "около 435 485 организаций")])
        self.assertIn("COPY-APPROX-EXACT", codes)


class TermTests(Base):
    def test_decimal_period(self):
        _, codes = self.run_case(replace=[("<b>Еще 1 месяц + 2 недели</b>", "<b>Еще 1,5 месяца</b>")])
        self.assertIn("TERM-PERIOD", codes)
        self.assertIn("COPY-BANNED", codes)

    def test_econ_head_with_leads(self):
        _, codes = self.run_case(replace=[("Тестовый тариф · 2 месяца + 2 недели<", "Тестовый тариф · 24 лида за 2 месяца + 2 недели<")])
        self.assertIn("ECON-HEAD-LEADS", codes)

    def test_payment_mismatch(self):
        _, codes = self.run_case(replace=[("два платежа по 56 000 р", "два платежа по 60 000 р")])
        self.assertIn("PAYMENT-MISMATCH", codes)


class GuaranteeTests(Base):
    def test_guarantee_mismatch(self):
        _, codes = self.run_case(replace=[("Не менее 36 лидов", "Не менее 40 лидов")])
        self.assertIn("GUARANTEE-MISMATCH", codes)

    def test_guarantee_above_forecast(self):
        cfg = copy.deepcopy(CONFIG)
        cfg["variants"][1]["guarantee_leads"] = 150
        _, codes = self.run_case(cfg=cfg, replace=[("Не менее 24 лидов", "Не менее 150 лидов")])
        self.assertIn("GUARANTEE-ABOVE-FORECAST", codes)

    def test_guarantee_missing_in_config(self):
        cfg = copy.deepcopy(CONFIG)
        del cfg["variants"][0]["guarantee_leads"]
        _, codes = self.run_case(cfg=cfg)
        self.assertIn("GUARANTEE-CONFIG", codes)


class EconomyTests(Base):
    def test_revenue_tamper(self):
        _, codes = self.run_case(replace=[("9 090 000 рублей", "9 900 000 рублей")])
        self.assertTrue(any(c.startswith("MATH") for c in codes), codes)

    def test_deal_count_format(self):
        _, codes = self.run_case(replace=[("≈ 15 сделок", "≈ 15,2 сделки")])
        self.assertIn("DEAL-COUNT-FORMAT", codes)


class CaseTests(Base):
    def test_story_mismatch(self):
        _, codes = self.run_case(replace=[("привели 23 лида", "привели 25 лидов")])
        self.assertIn("CASE-STORY", codes)

    def test_library_mismatch(self):
        _, codes = self.run_case(replace=[(">23<", ">25<"), ("привели 23 лида", "привели 25 лидов")])
        self.assertIn("CASE-LIBRARY", codes)


if __name__ == "__main__":
    unittest.main()
