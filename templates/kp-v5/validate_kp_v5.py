#!/usr/bin/env python3
"""Валидатор КП Call-Talk V5: BLOCK / WARN / OK.

Проверяет структурную идентичность утвержденному HTML, текстовые договоренности
и арифметику. НЕ подтверждает источники рынка, реальные продажи или рендер PDF.
"""
from __future__ import annotations

import argparse
import json
import difflib
import hashlib
import math
import re
import sys
from pathlib import Path

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

REFERENCE_NAME = "CALL-TALK_Эталон_КП_9_слайдов_v5.html"
# SHA Git blob V5. При изменении эталона обновлять SHA и тесты вместе.
REFERENCE_BLOB_SHA = "74563353d0f72f0c387181d3fa7be736ac9c0a1d"

FALLBACK_STRENGTHS_CARD_HTML = """<div class="card" style="padding:14px 18px;display:flex;flex-direction:column;justify-content:space-between;border:1.5px solid var(--primary-border);background:#FAF9FF;height:322px;">
<div style="display:flex;flex-direction:column;flex:1;">
<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
<span style="font-size:10.5px;font-weight:800;color:var(--primary);text-transform:uppercase;">НАШИ СИЛЬНЫЕ СТОРОНЫ</span>
<span style="font-size:10px;font-weight:700;color:var(--teal);background:var(--teal-light);padding:2px 7px;border-radius:999px;">CALL-TALK</span>
</div>
<h3 style="font-size:15px;font-weight:800;color:var(--primary);margin-bottom:10px;">Почему Call-Talk доверяют привлечение B2B-клиентов</h3>
<div style="display:flex;flex-direction:column;justify-content:space-around;flex:1;padding-top:8px;padding-bottom:6px;">
<div style="border-left:3px solid var(--primary-border);padding-left:10px;">
<div style="font-size:11.7px;font-weight:800;color:var(--text);margin-bottom:2px;">80+ клиентов из разных отраслей</div>
<div style="font-size:11px;line-height:1.4;color:var(--text-muted);">Работаем с производственными, ИТ, логистическими, оптовыми и сервисными B2B-компаниями.</div>
</div>
<div style="border-left:3px solid var(--primary-border);padding-left:10px;">
<div style="font-size:11.7px;font-weight:800;color:var(--text);margin-bottom:2px;">{{ПРЕИМУЩЕСТВО_2_ЗАГОЛОВОК}}</div>
<div style="font-size:11px;line-height:1.4;color:var(--text-muted);">{{ПРЕИМУЩЕСТВО_2_ТЕКСТ}}</div>
</div>
<div style="border-left:3px solid var(--primary-border);padding-left:10px;">
<div style="font-size:11.7px;font-weight:800;color:var(--text);margin-bottom:2px;">Оплата только за подтвержденные вами лиды</div>
<div style="font-size:11px;line-height:1.4;color:var(--text-muted);">Счет за подтвержденные лиды выставляем по итогам месяца.</div>
</div>
</div>
</div>
</div>"""
FIELD = re.compile(r"\{\{([^{}]+)\}\}")
NUMBER = r"[+-]?\d[\d \u00a0\u202f]*(?:[.,]\d+)?"
MONEY = re.compile(
    r"(" + NUMBER + r")\s*(млн|тыс)?\.?\s*руб\.?", re.IGNORECASE
)

parser = argparse.ArgumentParser(description=__doc__)
mode = parser.add_mutually_exclusive_group(required=True)
mode.add_argument("--template", type=Path, help="Проверить неизменность эталона")
mode.add_argument("--ready", type=Path, help="Проверить готовое клиентское КП")
parser.add_argument("--reference", type=Path, help="Эталон HTML, если не лежит рядом со скриптом")
parser.add_argument("--client", default="", help="Ожидаемое название клиента")
parser.add_argument("--config", type=Path, help="Параметры экономики и двух вариантов (JSON)")
parser.add_argument("--report-json", type=Path, help="Экспорт подробного отчета с кодами и причинами")
parser.add_argument("--cases", type=Path, help="Библиотека кейсов (по умолчанию ищется в корне репозитория)")
parser.add_argument("--approvals", type=Path, help="JSON со списком явно согласованных WARN-ID")
args = parser.parse_args()
errors: list[str] = []
warnings: list[str] = []
values: dict[str, str] = {}
diagnostics: list[dict] = []
approval_ids: set[str] = set()
if args.approvals:
    try:
        raw_approvals = json.loads(args.approvals.read_text(encoding="utf-8"))
        approval_ids = set(raw_approvals.get("approved", []))
        if not all(isinstance(k, str) for k in approval_ids):
            raise ValueError("approved должен содержать только ID строк")
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        errors.append(f"APPROVALS-001 | Некорректный файл решений: {exc}")


def check(condition: bool, description: str) -> None:
    if not condition:
        errors.append(description)


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u00a0", " ")).strip()



def detail(level: str, code: str, slide: int, actual: str, expected: str,
           reason: str, suggestion: str, *, reviewable: bool = False,
           path: str = "") -> None:
    """Каждая ошибка самостоятельна и не скрывает остальные."""
    actual, expected = norm(actual), norm(expected)
    import hashlib as _hashlib
    key = f"{code}-S{slide:02d}-" + _hashlib.sha1(
        f"{path}|{expected}|{actual}".encode("utf-8")).hexdigest()[:9]
    approved = reviewable and key in approval_ids
    severity = "OK" if approved else level
    item = dict(id=key, level=severity, original_level=level, slide=slide,
                location=path, actual=actual, expected=expected, reason=reason,
                suggestion=suggestion, reviewable=reviewable, approved=approved)
    diagnostics.append(item)
    message = (f"{key} | Слайд {slide} | {reason}; "
               f"Факт: {actual[:120]!r}; "
               f"Как исправить: {suggestion}")
    if severity == "BLOCK":
        errors.append(message)
    elif severity == "WARN":
        warnings.append(message)


def blob_sha(path: Path) -> str:
    data = path.read_bytes()
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()


def parse_number(value: str) -> float:
    clean = re.sub(r"[\s\u00a0\u202f]", "", value)
    if "," in clean and "." in clean:
        raise ValueError("неоднозначный разделитель в числе: " + value)
    if "." in clean and re.fullmatch(r"\d{1,3}(?:\.\d{3})+", clean):
        raise ValueError("разделитель тысяч точкой не поддерживается: " + value)
    return float(clean.replace(",", "."))


def parse_money(value: str) -> tuple[float, float]:
    match = MONEY.search(norm(value))
    if not match:
        raise ValueError("не найдено денежное значение в руб.: " + value[:100])
    number = match.group(1)
    factor = {"млн": 1_000_000, "тыс": 1_000, None: 1}[match.group(2)]
    amount = parse_number(number) * factor
    fractional = re.split(r"[.,]", number.replace(" ", "").replace("\u00a0", ""))
    if len(fractional) == 2:
        tolerance = factor * 0.5 * 10 ** (-len(fractional[1]))
    else:
        last = fractional[0].rstrip("0")
        trailing_zeros = len(fractional[0]) - len(last)
        tolerance = max(1, factor * 0.5 * (10 ** trailing_zeros))
    return amount, tolerance


def text(node: Tag | None) -> str:
    return norm(node.get_text(" ", strip=True)) if node else ""


def text_match(expected: str, actual: str, location: str) -> None:
    expected, actual = norm(expected), norm(actual)
    slide_match = re.search(r"(?:Слайд |slide-)(\d+)", location, re.I)
    page = int(slide_match.group(1)) if slide_match else 0
    if not FIELD.search(expected):
        if expected != actual and not any({expected, actual} <= fam for fam in PLURAL_FAMILIES):
            detail("WARN", "COPY-EDIT", page, actual, expected,
                   "Изменена постоянная формулировка эталона",
                   "Вернуть текст эталона либо согласовать именно эту редакцию",
                   reviewable=True, path=location)
        return

    pieces, fields, position = [], [], 0
    for match in FIELD.finditer(expected):
        pieces.append(re.escape(expected[position:match.start()]))
        pieces.append(r"(.+?)")
        fields.append(match.group(1))
        position = match.end()
    pieces.append(re.escape(expected[position:]))
    extracted = re.fullmatch("".join(pieces), actual, flags=re.S)
    if not extracted:
        detail("WARN", "COPY-STRUCTURE", page, actual, expected,
               "Формулировка вокруг заполняемого поля изменена",
               "Проверить фразу вручную; оставить смысл, согласовать текст или вернуть эталон",
               reviewable=True, path=location)
        # Не угадываем значения полей, если пользователь изменил целое предложение.
        return
    for name, value in zip(fields, extracted.groups()):
        value = norm(value)
        check(bool(value), f"FIELD-EMPTY | Слайд {page}, {location}: пустое поле {name}")
        if name in values:
            check(values[name] == value,
                  f"FIELD-CONFLICT | Слайд {page}, поле {name}: было {values[name]!r}, получено {value!r}")
        else:
            values[name] = value


def clean_children(tag: Tag) -> list[Tag | NavigableString]:
    return [
        item for item in tag.children
        if isinstance(item, Tag) or (
            isinstance(item, NavigableString)
            and not isinstance(item, Comment) and norm(str(item))
        )
    ]


def load_managers() -> dict:
    managers_path = Path(__file__).with_name("managers.json")
    if not managers_path.exists():
        managers_path = Path(__file__).resolve().parent.parent.parent / "config" / "managers.json"
    if managers_path.exists():
        try:
            return json.loads(managers_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def apply_manager_card(slide_tag: Tag, mgr: dict) -> None:
    card = slide_tag.select_one('div[style*="background: var(--primary)"]')
    if not card:
        return
    img = card.select_one("img")
    if img:
        img["alt"] = mgr.get("name", "Андрей")
        if mgr.get("photo"):
            img["src"] = mgr["photo"]
            img["style"] = "width: 100%; height: 100%; object-fit: cover; display: block;"
        else:
            img["src"] = "data:image/svg+xml;utf8,<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"60\" height=\"60\"></svg>"
            img["style"] = "width: 100%; height: 100%; object-fit: cover; display: none;"
        initials = img.find_next_sibling("div")
        if initials:
            initials.string = mgr.get("initials", "")
            if not mgr.get("photo"):
                initials["style"] = "width: 100%; height: 100%; display: flex; align-items: center; justify-content: center; background: rgba(255,255,255,0.2); color: white; font-weight: 800; font-size: 20px;"

    name = card.select_one('div[style*="font-size: 17px"]')
    if name:
        name.string = mgr["name"]
    title = card.select_one('div[style*="font-size: 12px"]')
    if title:
        title.string = mgr.get("title", "Ведущий специалист B2B-лидогенерации Call-Talk")
    note = card.select_one('div[style*="font-size: 11px"]')
    if note:
        note.string = mgr.get("note", "Персональное ведение кампании, контроль базы и качества каждого лида")
    email = card.select_one('a[href^="mailto:"]')
    if email:
        email["href"] = "mailto:" + mgr["email"]
        email.string = mgr["email"]


def attributes(node: Tag, page: int) -> dict:
    attrs = {}
    for key, val in node.attrs.items():
        if key == "src" and node.name == "img" and page == 9:
            check(str(val).startswith("data:image/"), "Слайд 9: фото должно быть встроено в HTML")
            attrs[key] = "<встроенное фото>"
        elif key == "alt" and node.name == "img" and page == 9:
            attrs[key] = "<менеджер>"
        elif key == "href" and node.name == "a" and page == 9 and str(val).startswith("mailto:"):
            attrs[key] = "<email менеджера>"
        else:
            attrs[key] = tuple(val) if isinstance(val, list) else val
    return attrs


def compare_nodes(reference: Tag | NavigableString, actual: Tag | NavigableString, page: int, path: str) -> None:
    if isinstance(reference, NavigableString):
        check(isinstance(actual, NavigableString), f"Слайд {page}: изменен тип узла {path}")
        if isinstance(actual, NavigableString):
            text_match(str(reference), str(actual), f"Слайд {page}, {path}")
        return
    if not isinstance(actual, Tag):
        check(False, f"Слайд {page}: пропал элемент {path}")
        return
    check(reference.name == actual.name, f"Слайд {page}: изменен тег {path}")
    check(attributes(reference, page) == attributes(actual, page),
          f"Слайд {page}: изменены CSS-классы, стили или атрибуты элемента {path}")
    expected = clean_children(reference)
    observed = clean_children(actual)
    if len(expected) != len(observed):
        check(False, f"Слайд {page}: изменено число блоков/подписей у {path} (эталон {len(expected)}, КП {len(observed)})")
        return
    for i, (left, right) in enumerate(zip(expected, observed), 1):
        compare_nodes(left, right, page, f"{path}/{i}")


INTERNAL_PHRASES = [
    (r"\b(?:с\s+его\s+слов|с\s+ее\s+слов|с\s+её\s+слов|со\s+слов|по\s+словам)\b", "служебная атрибуция"),
    (r"\b(?:todo|tbd|fixme|заполнить\s+позже|вставить\s+сюда|служебн\w+\s+пометк\w*|внутренн\w+\s+примечани\w*)\b", "внутренняя пометка"),
    (r"\b(?:баз\w*\s+лпр|mql|sql|мкл|скл)\b", "запрещенная маркетинговая терминология"),
    (r"\b(?:гаранти\w+\s+количеств\w+\s+лид\w*|без\s+доплат\s+за\s+фикс)\b", "несогласованное обещание лидов/доработки"),
    (r"\b(?:жестк\w*\s+(?:аутрич|outreach)|агрессивн\w*\s+(?:аутрич|outreach))\b", "недопустимый рекламный оборот"),
    (r"\b(?:до\s+)?300\s+писем\s*(?:в\s+день|/\s*день)\b", "устаревшее обещание объема"),
    (r"\b60\+\s+(?:клиент\w*|компани\w*|проект\w*)\b", "устаревшее число клиентов"),
    (r"\b(?:следует\s+отметить|важно\s+понимать|мы\s+не\s+уверены\s+в\s+расчетах)\b", "лишняя служебная оговорка"),
]
REVIEW_PHRASES = [
    (r"\b(?:это\s+лишь\s+предварительн\w+\s+гипотез\w*|предварительн\w+\s+(?:гипотез\w*|оценк\w*))\b", "обесценивающая оговорка"),
    (r"\b(?:возможн\w*\s+пересечени\w*|могут\s+быть\s+неточност\w*)\b", "оговорка о неточности"),
    (r"\b(?:по\s+наш\w+\s+оценк\w*|по\s+информации\s+клиент\w*)\b", "необязательное пояснение"),
    (r"\b(?:не\s+является\s+гаранти\w*|не\s+можем\s+гарантирова\w*)\b", "оговорка о гарантии; проверить существенность"),
]


def editorial_checks(slides: list[Tag]) -> None:
    forbidden_sources = re.compile(r"\b(?:key2sales|k2sales)\b", flags=re.I)
    harmful_disclaimer = re.compile(r"\b(?:мы\s+не\s+уверены\s+в\s+расчетах|расчеты\s+не\s+проверены)\b", flags=re.I)
    clumsy_phrase = re.compile(r"\bв\s+целевых\s+группах\s+компаний\b", flags=re.I)
    for slide_idx, slide in enumerate(slides, 1):
        source = norm(slide.get_text(" ", strip=True))
        lowered = source.casefold().replace("ё", "е")
        for match in re.finditer(r"₽", source):
            detail("BLOCK", "COPY-CURRENCY", slide_idx, match.group(0), "руб.",
                   "Графический знак валюты вместо текста", "Использовать 'руб.'")
        # На Слайде 4 в нижних плашках кейсов официально утверждена подпись "закрыто (со слов клиента)" (до 2 карточек).
        lowered_for_internal = lowered
        if slide_idx == 3:
            lowered_for_internal = re.sub(r"закрыто\s*\(со\s+слов\s+клиента\)", "закрыто", lowered_for_internal, count=2)
        for pattern, reason in INTERNAL_PHRASES:
            for match in re.finditer(pattern, lowered_for_internal, flags=re.I):
                detail("BLOCK", "COPY-FORBIDDEN", slide_idx, lowered_for_internal[match.start():match.end()], "",
                       reason, "Удалить служебную терминологию или недопустимое обещание")
        for pattern, reason in REVIEW_PHRASES:
            for match in re.finditer(pattern, lowered, flags=re.I):
                detail("WARN", "COPY-TONE", slide_idx, source[match.start():match.end()], "",
                       reason, "Проверить необходимость оговорки или убрать",
                       reviewable=True)
        for match in harmful_disclaimer.finditer(source):
            detail("BLOCK", "COPY-UNSUPPORTED", slide_idx, source[match.start():match.end()], "",
                   "Необоснованная или служебная оговорка о недостоверности расчета",
                   "Убрать оговорку и проверить сами исходные данные и расчет")
        for match in forbidden_sources.finditer(source):
            detail("BLOCK", "COPY-OUTSIDE-SOURCE", slide_idx, source[match.start():match.end()], "",
                   "В клиентском тексте упомянут посторонний сервис",
                   "Убрать название сервиса. Метод отбора объяснить без источника или оставить его во внутренней записке")
        for match in clumsy_phrase.finditer(source):
            detail("WARN", "COPY-AUDIENCE", slide_idx, source[match.start():match.end()], "в крупных компаниях",
                   "Неестественная формулировка целевой аудитории",
                   "Заменить на 'в крупных компаниях'", reviewable=True)


def ru_plural_category(n: int) -> str:
    n = abs(n)
    if 11 <= (n % 100) <= 19:
        return "many"
    rem = n % 10
    if rem == 1:
        return "one"
    if rem in (2, 3, 4):
        return "few"
    return "many"


CASE_DEAL_FORMS = {
    "one": {"сделка", "договор", "контракт", "подписка", "партнер", "объект"},
    "few": {"сделки", "договора", "контракта", "подписки", "партнера", "объекта"},
    "many": {"сделок", "договоров", "контрактов", "подписок", "партнеров", "объектов"},
}
CASE_LEAD_FORMS = {
    "one": {"лид"},
    "few": {"лида"},
    "many": {"лидов"},
}


def case_checks() -> None:
    """Проверка полей Слайда 4 (стандарт 2 кейса или резервный вариант 1 кейс + сильные стороны)."""
    for idx in (1, 2):
        prefix = f"КЕЙС_{idx}_"
        for num_suffix in ("КОНТАКТЫ", "ЦЕНА_ЛИДА"):
            num_field = prefix + num_suffix
            if num_field in values:
                try:
                    val = parse_number(values[num_field])
                    check(val > 0, f"CASE-NUM | Слайд 4, {num_field} должно быть положительным числом")
                except ValueError as exc:
                    check(False, f"CASE-NUM | Слайд 4, {num_field}: {exc}")

        leads_key = prefix + "ЛИДЫ_ТЕКСТ"
        if leads_key in values:
            raw_leads = values[leads_key]
            m = re.fullmatch(r"(\d[\d \u00a0\u202f]*)\s+([а-яё]+)", raw_leads, flags=re.I)
            if not m:
                detail("BLOCK", "CASE-LEADS-FORMAT", 4, raw_leads, "например, '23 лида' или '81 лид'",
                       f"Неверный формат показателя лидов в Кейсе {idx} на Слайде 4",
                       "Указать число и правильную форму слова: лид / лида / лидов")
            else:
                cnt = int(parse_number(m.group(1)))
                word = m.group(2).casefold().replace("ё", "е")
                cat = ru_plural_category(cnt)
                if word not in CASE_LEAD_FORMS[cat]:
                    expected_word = next(iter(CASE_LEAD_FORMS[cat]))
                    detail("BLOCK", "CASE-GRAMMAR", 4, raw_leads, f"{m.group(1)} {expected_word}",
                           f"Неверное склонение слова 'лид' в Кейсе {idx} на Слайде 4",
                           f"Исправить на '{m.group(1)} {expected_word}'")

        deals_key = prefix + "ДОГОВОРЫ_ТЕКСТ"
        if deals_key in values:
            raw_deals = values[deals_key]
            m = re.fullmatch(r"(\d[\d \u00a0\u202f]*)\s+([а-яё]+)", raw_deals, flags=re.I)
            if not m:
                detail("BLOCK", "CASE-DEALS-FORMAT", 4, raw_deals, "например, '2 сделки' или '7 договоров'",
                       f"Неверный формат показателя закрытых договоров/сделок в Кейсе {idx} на Слайде 4",
                       "Указать число и правильную форму слова (договоров, сделки, подписок и т.д.)")
            else:
                cnt = int(parse_number(m.group(1)))
                word = m.group(2).casefold().replace("ё", "е")
                all_known = set().union(*CASE_DEAL_FORMS.values())
                if word in all_known:
                    cat = ru_plural_category(cnt)
                    if word not in CASE_DEAL_FORMS[cat]:
                        detail("BLOCK", "CASE-GRAMMAR", 4, raw_deals, "",
                               f"Неверное склонение существительного при числе сделок/договоров в Кейсе {idx} на Слайде 4",
                               "Согласовать форму слова с числительным (например: 2 сделки, 7 договоров)")

        title_key = prefix + "НАЗВАНИЕ"
        if title_key in values:
            title_val = values[title_key]
            if re.search(r"\b(?:ооо|ао|зао|пао|ип|gogym|citystaff|priceva|unicraft)\b", title_val, flags=re.I):
                detail("BLOCK", "CASE-NDA-NAME", 4, title_val, "обезличенный заголовок без названия компании",
                       f"В Кейсе {idx} на Слайде 4 кейс подается под NDA без указания названия компании",
                       "Убрать название бренда/юрлица и сформулировать через выход на ЦА или чек")

    if "КЕЙС_1_НАЗВАНИЕ" in values and "КЕЙС_2_НАЗВАНИЕ" in values:
        if values["КЕЙС_1_НАЗВАНИЕ"].casefold() == values["КЕЙС_2_НАЗВАНИЕ"].casefold():
            detail("BLOCK", "CASE-DUPLICATE", 4, values["КЕЙС_2_НАЗВАНИЕ"], "два разных релевантных кейса",
                   "На Слайде 4 продублирован один и тот же кейс дважды",
                   "Подобрать второй отличающийся кейс из библиотеки либо использовать резервный блок сильных сторон справа")


def market_checks(slide: Tag) -> None:
    rows = slide.select("table.data-table tbody tr")
    check(len(rows) == 6, "Слайд 2: должны быть 5 сегментов и 1 итог")
    if len(rows) != 6:
        return
    nums = []
    for i, row in enumerate(rows[:5], 1):
        cells = row.select("td")
        if len(cells) != 4:
            check(False, f"Слайд 2: сегмент {i} должен иметь четыре ячейки")
            continue
        try:
            nums.append(int(parse_number(text(cells[-1]))))
        except ValueError:
            check(False, f"Слайд 2: численность сегмента {i} должна быть числом")
    try:
        total = int(parse_number(text(rows[-1].select("td")[-1])))
        if len(nums) == 5:
            check(sum(nums) == total,
                  f"Слайд 2: итог {total} не совпадает с суммой пяти сегментов {sum(nums)}")
    except (IndexError, ValueError):
        check(False, "Слайд 2: итоговая численность должна быть числом")


def parse_forecast(text_value: str) -> tuple[int, int]:
    match = re.search(r"(\d+)\s*[–—-]\s*(\d+)", text_value)
    if not match:
        singleton = re.fullmatch(r"\s*(\d+)\s*", text_value)
        if singleton:
            value = int(singleton.group(1))
            return value, value
        raise ValueError(f"нет корректного числа или диапазона прогноза: {text_value!r}")
    return int(match.group(1)), int(match.group(2))



def financial_checks(slides: list[Tag]) -> None:
    """Проверка реальных параметров конфигурации, не универсальных 25–42/60–100."""
    if not args.config or not args.config.is_file():
        check(False, "CONFIG-001 | Для готового КП нужен JSON с параметрами (--config)")
        return
    try:
        cfg = json.loads(args.config.read_text(encoding="utf-8"))
        mode = cfg["mode"]
        boxes = int(cfg["boxes"])
        touches = int(cfg["touches"])
        avg_check = float(cfg["avg_check_rub"])
        conversion = float(cfg["conversion"])
        margin = float(cfg["margin"])
        variants = cfg["variants"]
        if mode not in ("terms", "qualification"):
            raise ValueError("mode должен быть terms или qualification")
        if len(variants) != 2 or boxes <= 0 or touches <= 0 or avg_check <= 0 or not 0 < conversion <= 1 or not 0 < margin <= 1:
            raise ValueError("некорректные параметры конфигурации")
    except (KeyError, ValueError, TypeError, json.JSONDecodeError) as exc:
        check(False, f"CONFIG-002 | Неверный JSON: {exc}")
        return

    def shown_number(name: str) -> float:
        return parse_number(values[name])

    def shown_money(name: str) -> float:
        return parse_money(values[name] + " руб." if not re.search(r"руб", values[name]) else values[name])[0]

    def check_equal(name: str, expected: float, location: str, tolerance: float = 0.5) -> None:
        try:
            found = shown_number(name)
            check(abs(found - expected) <= tolerance,
                  f"MATH-{location} | {name}: указано {found:g}, нужно {expected:g}")
        except (KeyError, ValueError) as exc:
            check(False, f"MATH-{location} | {name}: {exc}")

    def check_amount(name: str, expected: float, location: str, tolerance: float = 1) -> None:
        try:
            found = shown_money(name)
            check(abs(found - expected) <= tolerance,
                  f"MATH-{location} | {name}: указано {found:g} руб., нужно {expected:g} руб.")
        except (KeyError, ValueError) as exc:
            check(False, f"MATH-{location} | {name}: {exc}")

    check_equal("ЧИСЛО_ЯЩИКОВ", boxes, "BOXES")
    # Частота касаний может отсутствовать в клиентском тексте по редакторскому решению.
    # При этом почтовые объемы и число контактов обязательно проверяются ниже.
    if "ЧИСЛО_КАСАНИЙ" in values:
        check_equal("ЧИСЛО_КАСАНИЙ", touches, "TOUCHES")
    if boxes != 10:
        detail("WARN", "CONFIG-BOXES", 5, str(boxes), "10", "Нестандартное количество почтовых ящиков", "Проверить согласование и пересчитать охват во всех слайдах", reviewable=True)
    if touches != 3:
        detail("WARN", "CONFIG-TOUCHES", 5, str(touches), "3", "Изменено число касаний", "Проверить согласование и пересчитать количество писем", reviewable=True)
    if conversion != .15:
        detail("WARN", "CONFIG-CONVERSION", 6, f"{conversion:.1%}", "15%", "Конверсия отличается от сценарной по умолчанию", "Проверить исходные данные и согласование расчетной конверсии", reviewable=True)
    if margin != .15:
        detail("WARN", "CONFIG-MARGIN", 6, f"{margin:.1%}", "15%", "Маржинальность отличается от сценарной по умолчанию", "Проверить источник маржинальности и пересчет прибыли", reviewable=True)
    if mode == "terms" and [int(v.get("months", 0)) for v in variants] != [4, 2]:
        detail("WARN", "CONFIG-TERM", 5, str([v.get("months") for v in variants]), "[4, 2]", "Изменены стандартные сроки двух тарифов", "Проверить согласованные сроки и фикс за каждый вариант", reviewable=True)
    if mode == "qualification" and variants[0].get("months") != variants[1].get("months"):
        detail("WARN", "CONFIG-MODE", 5, str([v.get("months") for v in variants]), "одинаковый срок", "Для форматов квалификации указаны разные сроки", "Проверить намеренность сравнения и критерии результата", reviewable=True)
    if mode == "terms":
        for i, default in enumerate((39000, 56000)):
            if int(variants[i].get("monthly_fixed_rub", 0)) != default:
                detail("WARN", "CONFIG-PRICE", 5, str(variants[i].get("monthly_fixed_rub")), str(default), f"Вариант {i+1}: нестандартный фикс", "Сверить действующие согласованные коммерческие условия", reviewable=True, path=f"variant-{i+1}")

    try:
        displayed = values["ЭКОНОМИКА_ИСХОДНЫЕ_ДАННЫЕ"]
        percents = [float(x.replace(",", ".")) / 100 for x in re.findall(r"(\d+(?:[.,]\d+)?)\s*%", displayed)]
        shown_check = parse_money(displayed)[0]
        check(len(percents) >= 2 and abs(percents[0] - conversion) <= .00001 and abs(percents[1] - margin) <= .00001,
              "MATH-ASSUMPTIONS | Конверсия и маржа в подписи не совпадают с JSON")
        check(abs(shown_check - avg_check) <= 1,
              "MATH-ASSUMPTIONS | Чек в подписи не совпадает с JSON")
    except (KeyError, ValueError) as exc:
        check(False, f"MATH-ASSUMPTIONS | Не удалось разобрать исходные параметры: {exc}")

    # Оба периода и суммы сопоставляются с одной конфигурацией; карточка 1 соответствует слайду 7.
    for i, (variant, slide_no) in enumerate(zip(variants, (6, 5)), 1):
        loc = f"SLIDE-{slide_no}"
        prefix = f"ВАРИАНТ_{i}_"
        try:
            months = int(variant["months"])
            monthly = float(variant["monthly_fixed_rub"])
            lead_price = float(variant["lead_price_rub"])
            estimate_leads = int(variant["leads_calc"])
            periods = variant["periods"]
            if months <= 0 or monthly < 0 or lead_price <= 0 or len(periods) != 2:
                raise ValueError("некорректные срок, цены или количество периодов")
            counts = [int(p["contacts"]) for p in periods]
            rates = [(float(p["rate_low"]), float(p["rate_high"])) for p in periods]
            if any(n <= 0 for n in counts) or any(not 0 <= lo <= hi <= 1 for lo, hi in rates):
                raise ValueError("некорректный охват или интервалы конверсии контакта в лид")
            lows = [round(n * lo) for n, (lo, hi) in zip(counts, rates)]
            highs = [round(n * hi) for n, (lo, hi) in zip(counts, rates)]
            total_contacts = sum(counts)
            letters = total_contacts * touches
            leads_min, leads_max = sum(lows), sum(highs)
            if not leads_min <= estimate_leads <= leads_max:
                raise ValueError(f"расчет {estimate_leads} лидов вне диапазона {leads_min}–{leads_max}")
        except (KeyError, ValueError, TypeError) as exc:
            check(False, f"CONFIG-{loc} | Параметры варианта {i}: {exc}")
            continue
        budget = months * monthly + estimate_leads * lead_price
        deals = estimate_leads * conversion
        revenue = deals * avg_check
        profit = revenue * margin - budget
        payback = math.ceil(budget / (avg_check * margin))
        check_equal(prefix + "ФИКС_МЕС", monthly, loc)
        check_equal(prefix + "ФИКС_ВСЕГО", months * monthly, loc)
        check_equal(prefix + "ЦЕНА_ЛИДА", lead_price, loc)
        check_equal(prefix + "КОНТАКТЫ", total_contacts, loc)
        check_equal(prefix + "ПИСЬМА", letters, loc)
        check_amount(prefix + "БЮДЖЕТ", budget, loc)
        check_amount(prefix + "ВЫРУЧКА", revenue, loc, tolerance=max(1, abs(revenue) * .00001))
        check_amount(prefix + "ПРИБЫЛЬ", profit, loc, tolerance=max(1, abs(profit) * .00001))
        for t in (1, 2):
            check_equal(prefix + f"КОНТАКТЫ_{t}", counts[t-1], loc)
            check_equal(prefix + f"ПИСЬМА_{t}", counts[t-1] * touches, loc)
            try:
                lo, hi = parse_forecast(values[prefix + f"ЛИДЫ_{t}"])
                check((lo, hi) == (lows[t-1], highs[t-1]),
                      f"MATH-{loc} | Диапазон лидов периода {t}: {lo}–{hi}, нужно {lows[t-1]}–{highs[t-1]}")
            except (KeyError, ValueError) as exc:
                check(False, f"MATH-{loc} | Диапазон периода {t}: {exc}")
        try:
            lo, hi = parse_forecast(values[prefix + "ПРОГНОЗ"])
            check((lo, hi) == (leads_min, leads_max),
                  f"MATH-{loc} | Итоговый прогноз {lo}–{hi}, рассчитано {leads_min}–{leads_max}")
            shown_payback = parse_number(re.search(r"\d+", values[prefix + "ОКУПАЕМОСТЬ"]).group())
            check(shown_payback == payback, f"MATH-{loc} | Окупаемость с {payback}-го договора, не с {shown_payback:g}-го")
        except (KeyError, AttributeError, ValueError) as exc:
            check(False, f"MATH-{loc} | Итоговая воронка: {exc}")
        # Отдельная проверка клиентского текста не зависит от остальных полей воронки.
        deal_field = prefix + "ДОГОВОРЫ"
        deal_text = values.get(deal_field, "")
        expected_count = round(deals)
        def deal_word(n: int) -> str:
            if n % 10 == 1 and n % 100 != 11:
                return "сделка"
            if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
                return "сделки"
            return "сделок"
        expected_text = f"{expected_count} {deal_word(expected_count)}"
        match = re.fullmatch(r"(?:≈ )?(0|[1-9][0-9]*) (сделка|сделки|сделок)", deal_text)
        if not match or match.group(2) != deal_word(int(match.group(1))):
            detail("BLOCK", "DEAL-COUNT-FORMAT", slide_no, deal_text, expected_text,
                   "Число сделок должно быть целым с одним согласованным словом; допустим префикс ≈, без дополнительного текста",
                   f"Указать только {expected_text!r}", path=deal_field)
        else:
            shown_deals = int(match.group(1))
            check(shown_deals == expected_count,
                  f"MATH-{loc} | Число договоров: {shown_deals}, ожидалось {expected_count}")
        # Любой вариант имеет те же блоки, строку итогов и защиту значимых чисел.
        table = slides[slide_no-1].select_one(".benefit-table")
        check(table is not None and len(table.select("tbody tr")) == 4, f"STRUCT-{loc} | Ожидаются два периода, итог и бюджет")
        if table:
            rows = table.select("tbody tr")
            if len(rows) == 4:
                total = rows[2].select("td")
                check(len(total) == 4, f"STRUCT-{loc} | В итоговой строке четыре ячейки")
                if len(total) == 4:
                    try:
                        check(parse_number(text(total[1])) == total_contacts,
                              f"MATH-{loc} | Итог контактов не равен {total_contacts}")
                        check(parse_number(text(total[2])) == letters,
                              f"MATH-{loc} | Итог писем не равен {letters}")
                    except ValueError:
                        check(False, f"MATH-{loc} | Нечисловой итог контактов или писем")
    try:
        expected = cfg.get("client", "").strip()
        check(expected and values.get("КОМПАНИЯ", "").casefold() == expected.casefold(),
              "CONFIG-CLIENT | Клиент в JSON и КП не совпадает")
    except (AttributeError, TypeError):
        check(False, "CONFIG-CLIENT | Некорректное имя клиента")

# ==================== Call-Talk: расширенные проверки нашего эталона ====================
# Все правила ниже появились из реальной приемки КП. BLOCK нельзя согласовать ID,
# WARN согласуется адресно через --approvals.

PLURAL_FAMILIES = [
    {"лид", "лида", "лидов"},
    {"сделка", "сделки", "сделок"},
]

BANNED_PHRASES = [
    (r"гарантированн\w*\s+минимум\w*", "Гарантия смешана с экономикой: экономика считается по прогнозу",
     "Убрать 'гарантированный минимум'; гарантию показывать только плашкой тарифа на слайде 4"),
    (r"гаранти[яю]\s+по\s+договору\s*:", "Старая формулировка гарантии в баннере",
     "Гарантию показывать плашкой 'Не менее N лидов по договору' у тарифа"),
    (r"\bcpl\b", "Служебная метрика CPL в клиентском тексте", "Убрать CPL, оставить 'Подтвержденный интерес'"),
    (r"в\s+том\s+числе\s+с\s+производител\w*", "Грамматически сломанная фраза про клиентов",
     "Работаем с производственными, ИТ, логистическими и сервисными B2B-компаниями."),
    (r"работаем\s+со\s+средним\s+бизнесом", "Читается как ограничение Call-Talk только средним бизнесом",
     "Убрать фразу из условий"),
    (r"кейс\s+компании\s+по\b", "Тавтология в заголовке кейса", "Формулировать через задачу и чек: 'Заказная IT-разработка, чек от 1,5 млн р'"),
    (r"привлекали\s+заказчиков\s+на\b", "Неестественное управление", "Искали заказчиков на ..."),
    (r"масштаб\w*\s+рассыл\w*", "Слово 'рассылка' в клиентском тексте", "Выберем тариф и объем охвата"),
    (r"осуществля\w*", "Канцелярит", "Переписать глаголом: 'Лиды оплачиваются после того, как вы подтвердите результат.'"),
    (r"целев\w+\s+контакт\w*\s+в\s+месяц\s+со\s+второго\s+месяца", "Отклоненная подпись про охват со второго месяца",
     "Оставить подпись эталона 'Подготовим почту и настроим отправку персональных писем.'"),
    (r"\bпо\s+модели\b", "Служебная пометка о расчете", "Убрать"),
    (r"\b\d+[.,]\d+\s+месяц\w*", "Срок дробью", "Писать 'N месяц(а) + N недели'"),
    (r"\b(?:лучш\w+\s+на\s+рынке|уникальн\w+|инновационн\w+|мы\s+рады)\b", "Рекламный штамп", "Заменить фактом"),
]

STYLE_WARNS = [
    (r"ё", "Буква ё в новом тексте", "Писать е"),
    (r"—", "Длинное тире в новом тексте", "Переписать без тире или через двоеточие/запятую"),
    (r"рассылк\w*", "Слово 'рассылка' в клиентском тексте", "Персональные письма / охват"),
]

STD_RATES = {1: (8 / 600, 10 / 600), 2: (17 / 1500, 20 / 1500)}
RATE_EPS = 0.0003


def ru_form(n: int, one: str, few: str, many: str) -> str:
    cat = ru_plural_category(n)
    return {"one": one, "few": few, "many": many}[cat]


def term_text(total_months: float) -> str:
    """3.75 -> '3 месяца + 3 недели', 0.5 -> '2 недели', 2 -> '2 месяца'."""
    whole = int(math.floor(total_months + 1e-9))
    weeks = int(round((total_months - whole) * 4))
    if weeks == 4:
        whole, weeks = whole + 1, 0
    parts = []
    if whole:
        parts.append(f"{whole} " + ru_form(whole, "месяц", "месяца", "месяцев"))
    if weeks:
        parts.append(f"{weeks} " + ru_form(weeks, "неделя", "недели", "недель"))
    return " + ".join(parts) if parts else "0 месяцев"


def load_cfg() -> dict | None:
    try:
        return json.loads(args.config.read_text(encoding="utf-8")) if args.config and args.config.is_file() else None
    except (OSError, json.JSONDecodeError):
        return None


def find_cases_library() -> Path | None:
    if getattr(args, "cases", None):
        return args.cases if args.cases.is_file() else None
    here = Path(__file__).resolve()
    for parent in list(here.parents)[:4]:
        candidate = parent / "БИБЛИОТЕКА_КЕЙСОВ_CALLTALK.md"
        if candidate.is_file():
            return candidate
    return None


def int_value(name: str) -> int | None:
    try:
        return int(parse_number(values[name]))
    except (KeyError, ValueError):
        return None


def banned_checks(slides: list[Tag]) -> None:
    for slide_idx, slide in enumerate(slides, 1):
        source = norm(slide.get_text(" ", strip=True))
        lowered = source.casefold().replace("ё", "е")
        for pattern, reason, fix in BANNED_PHRASES:
            for match in re.finditer(pattern, lowered, flags=re.I):
                detail("BLOCK", "COPY-BANNED", slide_idx, source[match.start():match.end()], "", reason, fix)
        for match in re.finditer(r"\bоколо\s+(\d{1,3}(?:[ \u00a0]\d{3})+)\b", source, flags=re.I):
            if int(parse_number(match.group(1))) % 1000:
                detail("BLOCK", "COPY-APPROX-EXACT", slide_idx, match.group(0), "",
                       "'Около' рядом с точным числом", "Убрать 'около' или округлить число")
    for name, value in values.items():
        for pattern, reason, fix in STYLE_WARNS:
            for match in re.finditer(pattern, value, flags=re.I):
                detail("WARN", "COPY-STYLE", 0, value, "", f"{reason} (поле {name})", fix,
                       reviewable=True, path=name)
                break


def term_checks(cfg: dict) -> None:
    variants = cfg.get("variants", [])
    for i, (variant, slide_no) in enumerate(zip(variants, (6, 5)), 1):
        prefix = f"ВАРИАНТ_{i}_"
        try:
            total = float(variant["months"]) + float(variant.get("bonus_months", 0))
        except (KeyError, TypeError, ValueError):
            continue
        expected_term = term_text(total)
        shown = values.get(prefix + "СРОК_ТЕКСТ", "")
        if shown != expected_term:
            detail("BLOCK", "TERM-TEXT", 4, shown, expected_term,
                   f"Вариант {i}: срок не совпадает с оплаченными месяцами и бонусом из JSON",
                   f"Указать '{expected_term}'", path=prefix + "СРОК_ТЕКСТ")
        p1 = values.get(prefix + "ПЕРИОД_1", "")
        if p1 != "1-й месяц":
            detail("BLOCK", "TERM-PERIOD", slide_no, p1, "1-й месяц",
                   f"Вариант {i}: первый период всегда '1-й месяц'", "Указать '1-й месяц'", path=prefix + "ПЕРИОД_1")
        expected_p2 = "Еще " + term_text(total - 1)
        p2 = values.get(prefix + "ПЕРИОД_2", "")
        if p2 != expected_p2:
            detail("BLOCK", "TERM-PERIOD", slide_no, p2, expected_p2,
                   f"Вариант {i}: второй период не совпадает с остатком срока",
                   f"Указать '{expected_p2}'", path=prefix + "ПЕРИОД_2")
        for key in ("ЭКОНОМИКА_ЗАГОЛОВОК", "ЭКОНОМИКА_МЕТКА"):
            shown_head = values.get(prefix + key, "")
            if re.search(r"\d+\s+лид", shown_head, flags=re.I):
                detail("BLOCK", "ECON-HEAD-LEADS", slide_no, shown_head, "",
                       "Число лидов в заголовке экономики смешивает гарантию и прогноз",
                       "Оставить в заголовке только тариф и срок", path=prefix + key)
            if shown_head and expected_term not in shown_head:
                detail("WARN", "ECON-HEAD-TERM", slide_no, shown_head, expected_term,
                       "Заголовок экономики не называет срок тарифа", "Добавить срок тарифа",
                       reviewable=True, path=prefix + key)
        if cfg.get("mode") == "terms":
            name = values.get(prefix + "НАЗВАНИЕ", "")
            if name and name != expected_term:
                detail("WARN", "TERM-NAME", 4, name, expected_term,
                       "Название тарифа не совпадает со сроком", "Название тарифа = срок",
                       reviewable=True, path=prefix + "НАЗВАНИЕ")
        bonus = float(variant.get("bonus_months", 0) or 0)
        if bonus:
            weeks = int(round(bonus * 4))
            cond = values.get("ОПИСАНИЕ_УСЛОВИЙ", "")
            bonus_txt = term_text(bonus)
            if f"+{bonus_txt}" not in cond.replace("+ ", "+") and f"+{weeks} недел" not in cond:
                detail("WARN", "TERM-BONUS", 4, cond, f"+{bonus_txt}",
                       f"Вариант {i}: бонус к сроку не назван в условиях", "Назвать бонус в описании условий",
                       reviewable=True, path="ОПИСАНИЕ_УСЛОВИЙ")


def reach_checks(cfg: dict) -> None:
    boxes = int(cfg.get("boxes", 10))
    first = int(cfg.get("first_contacts", 60 * boxes))
    monthly = int(cfg.get("monthly_contacts", 150 * boxes))
    if first != 60 * boxes or monthly != 150 * boxes:
        detail("WARN", "CONFIG-REACH-BASE", 4, f"{first}/{monthly}", f"{60*boxes}/{150*boxes}",
               "Охват в месяц не совпадает со стандартом 60 и 150 контактов на ящик",
               "Сверить охват со стандартом и согласованием", reviewable=True)
    for i, (variant, slide_no) in enumerate(zip(cfg.get("variants", []), (6, 5)), 1):
        try:
            total = float(variant["months"]) + float(variant.get("bonus_months", 0))
            counts = [int(p["contacts"]) for p in variant["periods"]]
            rates = [(float(p["rate_low"]), float(p["rate_high"])) for p in variant["periods"]]
        except (KeyError, TypeError, ValueError):
            continue
        expected = [first, int(round(monthly * (total - 1)))]
        if counts != expected:
            detail("WARN", "CONFIG-REACH", slide_no, str(counts), str(expected),
                   f"Вариант {i}: охват не совпадает с моделью {first} + {monthly} × {total - 1:g} мес.",
                   "Пересчитать охват по ящикам и сроку с бонусом", reviewable=True, path=f"variant-{i}")
        for t, (lo, hi) in enumerate(rates, 1):
            std_lo, std_hi = STD_RATES[t]
            if lo < std_lo - RATE_EPS or hi > std_hi + RATE_EPS:
                detail("WARN", "CONFIG-RATE", slide_no, f"{lo:.4f}–{hi:.4f}", f"{std_lo:.4f}–{std_hi:.4f}",
                       f"Вариант {i}, период {t}: отклик выше или ниже стандарта (8–10 и 17–20+ лидов на 10 ящиков)",
                       "Сверить прогноз с 00_АКТУАЛЬНЫЕ_УСЛОВИЯ", reviewable=True, path=f"variant-{i}-p{t}")


def guarantee_checks(cfg: dict) -> None:
    for i, variant in enumerate(cfg.get("variants", []), 1):
        prefix = f"ВАРИАНТ_{i}_"
        field = prefix + "ГАРАНТИЯ_ЛИДОВ"
        if field not in values:
            continue
        shown = int_value(field)
        if shown is None or not re.fullmatch(r"\d+", values[field].replace(" ", "")):
            detail("BLOCK", "GUARANTEE-FORMAT", 4, values[field], "целое число",
                   "Гарантия должна быть целым числом лидов", "Указать число", path=field)
            continue
        cfg_g = variant.get("guarantee_leads")
        if cfg_g is None:
            detail("BLOCK", "GUARANTEE-CONFIG", 4, str(shown), "guarantee_leads в JSON",
                   f"Вариант {i}: гарантия на слайде есть, а в JSON нет", "Добавить guarantee_leads из договора", path=field)
            continue
        if shown != int(cfg_g):
            detail("BLOCK", "GUARANTEE-MISMATCH", 4, str(shown), str(cfg_g),
                   f"Вариант {i}: гарантия на слайде не совпадает с JSON", "Сверить с договором", path=field)
        try:
            lows = [round(int(p["contacts"]) * float(p["rate_low"])) for p in variant["periods"]]
            leads_min = sum(lows)
            if int(cfg_g) > leads_min:
                detail("BLOCK", "GUARANTEE-ABOVE-FORECAST", 4, str(cfg_g), f"≤ {leads_min}",
                       f"Вариант {i}: гарантия выше нижней границы прогноза", "Снизить гарантию или пересчитать охват", path=field)
            if int(variant["leads_calc"]) < int(cfg_g):
                detail("BLOCK", "GUARANTEE-ECON", 6 if i == 1 else 5, str(variant["leads_calc"]), f"≥ {cfg_g}",
                       f"Вариант {i}: экономика считается по числу ниже гарантии", "leads_calc не ниже гарантии", path=field)
        except (KeyError, TypeError, ValueError):
            pass


WORD_NUM = {"два": 2, "три": 3, "четыре": 4, "2": 2, "3": 3, "4": 4}


def payment_checks(cfg: dict) -> None:
    cond = values.get("ОПИСАНИЕ_УСЛОВИЙ", "")
    totals = []
    for v in cfg.get("variants", []):
        try:
            totals.append(int(v["months"]) * float(v["monthly_fixed_rub"]))
        except (KeyError, TypeError, ValueError):
            pass
    for m in re.finditer(r"\b(два|три|четыре|2|3|4)\s+платеж\w*\s+по\s+(\d[\d \u00a0]*)\s*(?:р\b|руб)", cond, flags=re.I):
        k = WORD_NUM[m.group(1).casefold()]
        amount = parse_number(m.group(2))
        if not any(abs(k * amount - t) < 1 for t in totals):
            detail("BLOCK", "PAYMENT-MISMATCH", 4, m.group(0), " / ".join(f"{t:,.0f}".replace(",", " ") for t in totals),
                   "Сумма платежей не равна фиксу ни одного тарифа", "Пересчитать платежи", path="ОПИСАНИЕ_УСЛОВИЙ")


def single_case_checks(slides: list[Tag]) -> None:
    if "КЕЙС_ЛИДЫ" not in values:
        return
    leads, deals = int_value("КЕЙС_ЛИДЫ"), int_value("КЕЙС_СДЕЛКИ")
    contacts, letters = int_value("КЕЙС_КОНТАКТЫ"), int_value("КЕЙС_ПИСЬМА")
    for name, val in (("КЕЙС_ЛИДЫ", leads), ("КЕЙС_СДЕЛКИ", deals), ("КЕЙС_КОНТАКТЫ", contacts), ("КЕЙС_ПИСЬМА", letters)):
        if val is None or val <= 0:
            detail("BLOCK", "CASE-NUM", 3, values.get(name, ""), "положительное целое", f"{name} должно быть числом", "Указать число", path=name)
    if None in (leads, deals, contacts, letters):
        return
    if letters < contacts:
        detail("BLOCK", "CASE-LETTERS", 3, f"{letters} < {contacts}", "писем ≥ контактов", "Писем меньше, чем контактов", "Проверить цифры кейса")
    if deals > leads:
        detail("BLOCK", "CASE-DEALS", 3, f"{deals} > {leads}", "сделок ≤ лидов", "Сделок больше, чем лидов", "Проверить цифры кейса")
    story = values.get("КЕЙС_ПРЕДЛОЖЕНИЕ", "")
    for m in re.finditer(r"(\d+)\s+лид", story):
        if int(m.group(1)) != leads:
            detail("BLOCK", "CASE-STORY", 3, m.group(0), f"{leads} лид…", "Число лидов в тексте кейса не совпадает с плашкой", "Свести к одному числу")
    for m in re.finditer(r"(\d+)\s+(?:закрыл\w*|сделк\w*|договор\w*)", story):
        if int(m.group(1)) != deals:
            detail("BLOCK", "CASE-STORY", 3, m.group(0), f"{deals} …", "Число сделок в тексте кейса не совпадает с плашкой", "Свести к одному числу")
    stats = norm(slides[2].get_text(" ", strip=True))
    for num, word, forms in ((leads, "лид", ("лид", "лида", "лидов")), (deals, "сделк", ("сделка", "сделки", "сделок"))):
        m = re.search(rf"\b{num}\s+({word}\w*)\s", stats + " ")
        want = ru_form(num, *forms)
        if m and m.group(1) != want:
            detail("BLOCK", "CASE-GRAMMAR", 3, m.group(0).strip(), f"{num} {want}", "Неверное склонение в плашке кейса", f"Указать '{want}'")
    lib = find_cases_library()
    if not lib:
        detail("WARN", "CASE-LIBRARY-MISSING", 3, "", "БИБЛИОТЕКА_КЕЙСОВ_CALLTALK.md",
               "Библиотека кейсов не найдена, цифры кейса не сверены", "Запустить из репозитория или передать --cases", reviewable=True)
        return
    rows = []
    for line in lib.read_text(encoding="utf-8").splitlines():
        cells = [c.strip().strip("*") for c in line.strip().strip("|").split("|")]
        if len(cells) >= 6 and re.fullmatch(r"\d{2}", cells[0]):
            try:
                rows.append((cells[0], cells[1], int(parse_number(cells[2])), int(parse_number(cells[3])), int(parse_number(cells[5]))))
            except ValueError:
                continue
    match = [r for r in rows if r[2] == contacts]
    if not match:
        detail("WARN", "CASE-LIBRARY", 3, f"{contacts} контактов", "кейс из библиотеки",
               "Кейс с такой базой не найден в библиотеке кейсов", "Проверить, что кейс реальный и из одного проекта", reviewable=True)
        return
    no, name, _, lib_leads, lib_deals = match[0]
    if (lib_leads, lib_deals) != (leads, deals):
        detail("BLOCK", "CASE-LIBRARY", 3, f"{leads} лидов / {deals} сделок", f"{lib_leads} / {lib_deals} (кейс {no}, {name})",
               "Цифры кейса не совпадают с библиотекой", "Взять все цифры из одного проекта библиотеки")


def ct_checks(slides: list[Tag]) -> None:
    banned_checks(slides)
    single_case_checks(slides)
    cfg = load_cfg()
    if not cfg:
        return
    term_checks(cfg)
    reach_checks(cfg)
    guarantee_checks(cfg)
    payment_checks(cfg)



def validate() -> None:
    source_path = args.template or args.ready
    reference = args.reference or Path(__file__).with_name(REFERENCE_NAME)
    if not source_path.exists():
        errors.append("Не найден проверяемый HTML: " + str(source_path))
        return
    if not reference.exists():
        errors.append("Не найден эталон HTML: " + str(reference))
        return
    expected_hash = blob_sha(reference)
    check(expected_hash == REFERENCE_BLOB_SHA,
          "Эталон HTML изменился без обновления валидатора. Нужна согласованная версия шаблона.")
    if args.template:
        check(blob_sha(source_path) == REFERENCE_BLOB_SHA,
              "Шаблон не совпадает с эталоном V5")
        return
    html = source_path.read_text(encoding="utf-8")
    check(not FIELD.search(html), "В готовом КП остались незаполненные поля {{...}}")
    original = BeautifulSoup(reference.read_text(encoding="utf-8"), "html.parser")
    ready = BeautifulSoup(html, "html.parser")
    original_slides = original.select(".slide")
    ready_slides = ready.select(".slide")
    check(len(original_slides) == len(ready_slides) == 9, "КП должно состоять ровно из девяти слайдов")
    expected_style = [x.get_text() for x in original.select("head style")]
    actual_style = [x.get_text() for x in ready.select("head style")]
    check(expected_style == actual_style, "Изменены CSS-стили эталона")
    if len(ready_slides) != 9:
        return
    # Поддержка резервного макета Слайда 4 (1 кейс + сильные стороны справа, только если 2-й кейс подобрать не удалось)
    ready_s4_cards = ready_slides[2].select(".card")
    orig_s4_cards = original_slides[2].select(".card")
    orig_has_strengths = len(orig_s4_cards) == 2 and "НАШИ СИЛЬНЫЕ СТОРОНЫ" in norm(orig_s4_cards[1].get_text(" ", strip=True))
    if len(ready_s4_cards) == 2 and len(orig_s4_cards) == 2 and not orig_has_strengths:
        right_text = norm(ready_s4_cards[1].get_text(" ", strip=True))
        if "НАШИ СИЛЬНЫЕ СТОРОНЫ" in right_text and "Почему Call-Talk доверяют" in right_text:
            fallback_card = BeautifulSoup(FALLBACK_STRENGTHS_CARD_HTML, "html.parser").select_one(".card")
            if fallback_card:
                orig_s4_cards[1].replace_with(fallback_card)
                detail("WARN", "CASE-SINGLE-FALLBACK", 4, "1 кейс + блок сильных сторон", "2 релевантных кейса",
                       "Использован резервный вариант Слайда 4 вместо стандартных 2 кейсов",
                       "По умолчанию размещать 2 кейса; если второй релевантный кейс подобрать не удалось, согласовать ID",
                       reviewable=True, path="slide-4/card-2")

    managers_registry = load_managers()
    if len(ready_slides) == 9 and managers_registry:
        ready_card = ready_slides[8].select_one('div[style*="background: var(--primary)"]')
        if ready_card:
            ready_email_elem = ready_card.select_one('a[href^="mailto:"]')
            ready_email = ready_email_elem.get_text(strip=True).lower() if ready_email_elem else ""
            matched_mgr = None
            for mgr in managers_registry.values():
                if mgr.get("email", "").lower() == ready_email:
                    matched_mgr = mgr
                    break
            if not matched_mgr:
                ready_name_elem = ready_card.select_one('div[style*="font-size: 17px"]')
                ready_name = ready_name_elem.get_text(strip=True).lower() if ready_name_elem else ""
                for mgr in managers_registry.values():
                    if mgr.get("name", "").lower() == ready_name:
                        matched_mgr = mgr
                        break
            if matched_mgr:
                apply_manager_card(original_slides[8], matched_mgr)
            else:
                detail("BLOCK", "MANAGER-UNAPPROVED", 9, ready_email or "контакт не найден",
                       "email из managers.json", "Менеджер не найден в официальном реестре Call-Talk",
                       "Указать контакт действующего менеджера Call-Talk из managers.json")
    for idx, (left, right) in enumerate(zip(original_slides, ready_slides), 1):
        compare_nodes(left, right, idx, f"slide-{idx}")
    check(len(ready.select("script")) == len(original.select("script")),
          "Добавлены несанкционированные скрипты")
    if args.client:
        check(norm(args.client).casefold() == values.get("КОМПАНИЯ", "").casefold(),
              "Название клиента не совпадает с параметром --client")
    editorial_checks(ready_slides)
    case_checks()
    market_checks(ready_slides[1])
    financial_checks(ready_slides)
    ct_checks(ready_slides)


try:
    validate()
except Exception as exc:
    errors.append(f"Необработанная ошибка проверки ({type(exc).__name__}): {exc}")
def outcome() -> int:
    # Общий список проверок не прерывается первой ошибкой.
    seen = set()
    for item in diagnostics:
        print(f"{item['level']} | {item['id']} | Слайд {item['slide']}"
              + (" | СОГЛАСОВАНО" if item["approved"] else ""))
        print("  Найдено: " + repr(item["actual"][:240]))
        if item["expected"]:
            print("  В эталоне: " + repr(item["expected"][:240]))
        print("  Причина: " + item["reason"])
        print("  Действие: " + item["suggestion"])
        if item["level"] == "WARN":
            print("  Для согласования: внесите ID в approved[] файла --approvals.")
    for entry in errors:
        if not any(entry.startswith(item["id"] + " |") for item in diagnostics):
            key=("BLOCK", entry)
            if key not in seen:
                print("BLOCK | " + entry)
                seen.add(key)
    for entry in warnings:
        if not any(entry.startswith(item["id"] + " |") for item in diagnostics):
            key=("WARN", entry)
            if key not in seen:
                print("WARN | " + entry)
                seen.add(key)
    verdict = "BLOCK" if errors else "WARN" if warnings else "OK"
    if args.report_json:
        args.report_json.parent.mkdir(parents=True, exist_ok=True)
        args.report_json.write_text(json.dumps({
            "verdict":verdict, "block_count":len(errors), "warn_count":len(warnings),
            "approved_count":sum(x["approved"] for x in diagnostics),
            "issues": diagnostics,
            "other_blocks":[x for x in errors if not any(x.startswith(i["id"] + " |") for i in diagnostics)],
            "other_warns":[x for x in warnings if not any(x.startswith(i["id"] + " |") for i in diagnostics)]
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"ИТОГ: {verdict} | BLOCK {len(errors)}, WARN {len(warnings)}, "
          f"согласованных замечаний {sum(x['approved'] for x in diagnostics)}")
    if not errors:
        print("OK | STRUCT-001 | Не обнаружено блокирующего нарушения структуры или расчетов.")
    print("Отчет проверяет только известные правила; рыночные оценки, источники и рендер необходимо сверить отдельно.")
    return 1 if errors else 0


sys.exit(outcome())
