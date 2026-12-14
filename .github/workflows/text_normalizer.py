import re
from num2words import num2words

try:
    import eyo as _eyo_mod
    _EYO = _eyo_mod.Eyo() if hasattr(_eyo_mod, "Eyo") else None
except Exception:
    _EYO = None

YO_FALLBACK = {
    "все": "всё", "еще": "ещё", "ее": "её", "мое": "моё", "твое": "твоё", "свое": "своё",
    "пошел": "пошёл", "пришел": "пришёл", "нашел": "нашёл", "ушел": "ушёл", "вышел": "вышел",
    "зашел": "зашёл", "перешел": "перешёл", "подошел": "подошёл", "прошел": "прошёл",
    "черный": "чёрный", "черная": "чёрная", "черное": "чёрное", "черные": "чёрные",
    "желтый": "жёлтый", "желтая": "жёлтая", "зеленый": "зелёный", "зеленая": "зелёная",
    "тяжелый": "тяжёлый", "тяжелая": "тяжёлая", "легкий": "лёгкий", "легкая": "лёгкая",
    "теплый": "тёплый", "теплая": "тёплая", "темный": "тёмный", "темная": "тёмная",
    "ребенок": "ребёнок", "слезы": "слёзы", "шепот": "шёпот", "звезды": "звёзды",
    "самолет": "самолёт", "вертолет": "вертолёт", "полет": "полёт", "лед": "лёд",
    "мед": "мёд", "огонек": "огонёк", "веселый": "весёлый", "серьезный": "серьёзный",
    "причем": "причём", "нипочем": "нипочём", "наперечет": "наперечёт", "вперед": "вперёд",
    "назад": "назад", "вдвоем": "вдвоём", "втроем": "втроём", "живет": "живёт",
    "идет": "идёт", "ведет": "ведёт", "несет": "несёт", "дает": "даёт", "узнает": "узнаёт",
}

ABBR_MAP = [
    (r"\bи\s*т\.\s*д\.", "и так далее"),
    (r"\bи\s*т\.\s*п\.", "и тому подобное"),
    (r"\bт\.\s*е\.", "то есть"),
    (r"\bт\.\s*к\.", "так как"),
    (r"\bт\.\s*н\.", "так называемый"),
    (r"\bт\.\s*о\.", "таким образом"),
    (r"\bи\s*др\.", "и другие"),
    (r"\bи\s*пр\.", "и прочее"),
    (r"\bсм\.\s*стр\.", "смотри страницу"),
    (r"\bстр\.\s*(\d+)", r"страница \1"),
    (r"\bпроф\.\s+", "профессор "),
    (r"\bакад\.\s+", "академик "),
    (r"\bген\.\s+", "генерал "),
    (r"\bул\.\s+", "улица "),
    (r"\bпр-т\s+", "проспект "),
    (r"\bпер\.\s+", "переулок "),
    (r"\bг\.\s*([А-ЯЁ])", r"город \1"),
    (r"(\d+)\s*г\.", r"\1 года"),
    (r"(\d+)\s*гг\.", r"\1 годов"),
    (r"(\d+)\s*км/ч\b", r"\1 километров в час"),
    (r"(\d+)\s*м/с\b", r"\1 метров в секунду"),
    (r"(\d+)\s*км\b", r"\1 километров"),
    (r"(\d+)\s*см\b", r"\1 сантиметров"),
    (r"(\d+)\s*мм\b", r"\1 миллиметров"),
    (r"(\d+)\s*кг\b", r"\1 килограммов"),
    (r"(\d+)\s*руб\.", r"\1 рублей"),
    (r"(\d+)\s*млн\b", r"\1 миллионов"),
    (r"(\d+)\s*млрд\b", r"\1 миллиардов"),
    (r"(\d+)\s*тыс\.", r"\1 тысяч"),
]

BRANDS_MAP = {
    "youtube": "Ютуб", "iphone": "Айфон", "ipad": "Айпад", "apple": "Эппл",
    "google": "Гугл", "windows": "Виндовс", "wi-fi": "Вай-Фай", "wifi": "Вай-Фай",
    "bluetooth": "Блютуз", "telegram": "Телеграм", "whatsapp": "Ватсап",
    "tiktok": "Тик-Ток", "instagram": "Инстаграм", "adobe": "Адобе",
    "photoshop": "Фотошоп", "python": "Пайтон", "github": "Гитхаб",
    "pdf": "пэ-дэ-эф", "mp3": "эм-пэ-три", "wav": "вав", "usb": "ю-эс-би",
}

LETTER_ABBRS = {
    "МВД": "эм-вэ-дэ", "ФСБ": "эф-эс-бэ", "СССР": "эс-эс-эс-эр", "США": "сэ-шэ-а",
    "МЧС": "эм-чэ-эс", "КГБ": "кэ-гэ-бэ", "РФ": "эр-эф", "СНГ": "эс-эн-гэ",
    "ДТП": "дэ-тэ-пэ", "НЛО": "эн-эл-о", "СМИ": "эс-эм-и", "ЭКГ": "э-кэ-гэ",
}

ORPHOEPY_MAP = {
    "конечно": "конешно", "скучно": "скушно", "нарочно": "нарошно",
    "яичница": "яишница", "скворечник": "скворешник", "пустячный": "пустяшный",
    "чтобы": "штобы", "что-то": "што-то", "пожалуйста": "пожалуста",
    "здравствуйте": "здраствуйте", "чувствовать": "чуствовать", "солнце": "сонце",
}

ROMAN_VALS = {'I': 1, 'V': 5, 'X': 10, 'L': 50, 'C': 100, 'D': 500, 'M': 1000}

def _roman_to_int(s):
    res, prev = 0, 0
    for ch in reversed(s.upper()):
        v = ROMAN_VALS.get(ch, 0)
        res += -v if v < prev else v
        prev = v
    return res
def _num_to_ru(val, ordinal=False, gender="m"):
    try:
        if ordinal:
            w = num2words(val, lang="ru", to="ordinal")
            if gender == "f" and w.endswith("ый"): w = w[:-2] + "ая"
            elif gender == "f" and w.endswith("ий"): w = w[:-2] + "ья"
            elif gender == "f" and w.endswith("ой"): w = w[:-2] + "ая"
            elif gender == "n" and w.endswith("ый"): w = w[:-2] + "ое"
            elif gender == "n" and w.endswith("ой"): w = w[:-2] + "ое"
            return w
        return num2words(val, lang="ru")
    except Exception:
        return str(val)

def clean_and_prepare_text(raw_text: str) -> str:
    if not raw_text:
        return ""
    t = raw_text.replace("\r\n", "\n").replace("\r", "\n")

    # 6. Очистка мусора PDF/Word: мягкие переносы, сноски, разрывы внутри абзацев
    t = re.sub(r"([а-яёА-ЯЁ])-\s*\n\s*([а-яёА-ЯЁ])", r"\1\2", t)
    t = re.sub(r"\[\d+\]", "", t)
    t = re.sub(r"(?<![.!?:;…—\n])\n(?=[а-яёa-z0-9«\"(])", " ", t)
    t = re.sub(r"[ \t]+", " ", t)

    # 13. Инициалы: убираем разрыв интонации на точках в А. С. Пушкин
    t = re.sub(r"\b([А-ЯЁ])\.\s*([А-ЯЁ])\.\s*([А-ЯЁ][а-яё]+)", r"\1 \2 \3", t)
    t = re.sub(r"\b([А-ЯЁ])\.\s*([А-ЯЁ][а-яё]+)", r"\1 \2", t)

    # 4 & 8. Сокращения и символы
    for pat, repl in ABBR_MAP:
        t = re.sub(pat, repl, t, flags=re.IGNORECASE)
    t = re.sub(r"№\s*(\d+)", r"номер \1", t)
    t = re.sub(r"§\s*(\d+)", r"параграф \1", t)
    t = re.sub(r"([+-]?\d+)\s*°\s*[CС]\b", r"\1 градусов Цельсия", t)
    t = re.sub(r"(\d+)\s*%", r"\1 процентов", t)
    t = t.replace("±", " плюс-минус ").replace("&", " и ")

    # 3. Римские цифры (XXI век, глава IV) и наращения (1-я, 2-го)
    def _repl_roman(m):
        num = _roman_to_int(m.group(1))
        return _num_to_ru(num, ordinal=True) if 1 <= num <= 50 else m.group(1)
    t = re.sub(r"\b([IVXLCDM]{2,6})\b(?=\s+(?:век|глава|часть|том|съезд|уровень))", _repl_roman, t, flags=re.IGNORECASE)

    def _repl_ord(m):
        num = int(m.group(1))
        suf = m.group(2).lower()
        g = "f" if suf in ("я", "ая", "ой", "ей") else ("n" if suf in ("е", "ое", "ее") else "m")
        return _num_to_ru(num, ordinal=True, gender=g)
    t = re.sub(r"\b(\d+)-(й|я|е|го|му|м|х|ми|ая|ое|ый|ий|ой)\b", _repl_ord, t, flags=re.IGNORECASE)

    # Дроби (1,5 -> одна целая пять десятых) и обычные числа
    def _repl_float(m):
        a, b = int(m.group(1)), int(m.group(2))
        return f"{_num_to_ru(a)} и {_num_to_ru(b)}"
    t = re.sub(r"\b(\d+)[,.](\d+)\b", _repl_float, t)
    t = re.sub(r"\b\d{1,9}\b", lambda m: _num_to_ru(int(m.group(0))), t)

    # 5. Латиница / бренды
    for eng, ru in BRANDS_MAP.items():
        t = re.sub(rf"\b{re.escape(eng)}\b", ru, t, flags=re.IGNORECASE)

    # 12 & 15. Буквенные аббревиатуры и анти-КАПС + растяжки (Аааа -> А-а)
    t = re.sub(r"([а-яёА-ЯЁ])\1{2,}", r"\1-\1", t)
    def _repl_caps(m):
        w = m.group(0)
        if w in LETTER_ABBRS: return LETTER_ABBRS[w]
        if w in ("ГОСТ", "ЗАГС", "МХАТ", "НАТО", "ООН", "ВУЗ", "ТЭЦ", "ГЭС"): return w.capitalize()
        return w.lower()
    t = re.sub(r"\b[А-ЯЁ]{2,}\b", _repl_caps, t)

    # 1. Авто-ёфикация
    if _EYO is not None:
        try: t = _EYO.restore(t)
        except Exception: pass
    def _repl_yo(m):
        w = m.group(0)
        lw = w.lower()
        if lw in YO_FALLBACK:
            rep = YO_FALLBACK[lw]
            return rep.capitalize() if w[0].isupper() else rep
        return w
    t = re.sub(r"\b[а-яА-Я]+\b", _repl_yo, t)

    # 11. Орфоэпия (чн -> шн, непроизносимые согласные)
    def _repl_orpho(m):
        w = m.group(0)
        rep = ORPHOEPY_MAP.get(w.lower(), w)
        return rep.capitalize() if w[0].isupper() else rep
    t = re.sub(r"\b[а-яёА-ЯЁ]+\b", _repl_orpho, t)

    # 2 & 10. Контекстные омографы и предлоги-клитики
    t = re.sub(r"\b(дверн\w+|висяч\w+|кодов\w+)\s+замок\b", r"\1 замоок", t, flags=re.IGNORECASE)
    t = re.sub(r"\b(старинн\w+|средневеков\w+|каменн\w+|королевск\w+)\s+замок\b", r"\1 заамок", t, flags=re.IGNORECASE)
    t = re.sub(r"\b(сколько|дорого|дёшево|не)\s+стоит\b", r"\1 стооит", t, flags=re.IGNORECASE)
    t = re.sub(r"\bна\s+руки\b", "наа руки", t, flags=re.IGNORECASE)
    t = re.sub(r"\bза\s+город\b", "заа город", t, flags=re.IGNORECASE)
    t = re.sub(r"\bпод\s+ноги\b", "поод ноги", t, flags=re.IGNORECASE)

    return t.strip()
