"""Parse explicit requests for a verified drug label."""
import re

COMMAND = re.compile(r"^\s*найди(?:те)?\s+инструкцию(?:\s+(?:к|для|на))?(?=$|[\s:])", re.I)
EXAMPLE = "Найди инструкцию к метформину 500 мг, пролонгированные таблетки"
RUSSIAN_NAMES = {
    "метформин": "metformin", "ибупрофен": "ibuprofen", "парацетамол": "acetaminophen",
    "аспирин": "aspirin", "амоксициллин": "amoxicillin", "омепразол": "omeprazole",
    "аторвастатин": "atorvastatin", "лозартан": "losartan", "семаглутид": "semaglutide",
    "апиксабан": "apixaban", "варфарин": "warfarin", "дапаглифлозин": "dapagliflozin",
    "эмпаглифлозин": "empagliflozin", "финеренон": "finerenone",
}
FORMS = {
    "extended_release_tablet": (
        r"(?:пролонгированн\w* таблет\w*|таблет\w*(?: с)? пролонгированн\w* высвобождени\w*|"
        r"пролонгированн\w* высвобождени\w*|(?:extended[- ]release(?: tablets?)?|er|xr))"
    ),
    "immediate_release_tablet": r"(?:обычн\w* таблет\w*|immediate[- ]release(?: tablets?)?)",
    "tablet": r"(?:таблет\w*|(?:oral )?tablets?)",
    "capsule": r"(?:капсул\w*|(?:oral )?capsules?)",
}


def is_label_request(question):
    return bool(COMMAND.match(question))


def parse_label_request(question):
    command = COMMAND.match(question)
    if not command:
        raise ValueError(f"Пример запроса: {EXAMPLE}")
    text = " ".join(question[command.end():].casefold().replace("ё", "е").split()).strip(" :,.!?")
    direct = re.fullmatch(r"rxcui\s*[:=]?\s*([0-9]{1,12})", text)
    if direct:
        return {"identifier": direct[1], "strength_mg": None, "form": None}
    product = re.fullmatch(
        r"([a-zа-я][a-zа-я0-9-]{1,79})(?:\s+([0-9]+(?:[.,][0-9]+)?)\s*(?:мг|mg))?"
        r"(?:[\s,;]+([^,;]+))?", text,
    )
    if not product:
        raise ValueError(f"Укажите название препарата, при необходимости дозировку и форму. Пример: {EXAMPLE}")
    name, strength, form_text = product.groups()
    if not name.isascii():
        name = next(
            (value for alias, value in RUSSIAN_NAMES.items()
             if re.fullmatch(re.escape(alias) + r"(?:а|у|е|ом)?", name)), None,
        )
        if name is None:
            raise ValueError("Укажите международное название препарата латиницей или его RxCUI.")
    form = next((key for key, pattern in FORMS.items() if form_text and re.fullmatch(pattern, form_text)), None)
    if form_text and not form:
        raise ValueError("Уточните форму: обычные таблетки, пролонгированные таблетки или капсулы.")
    return {"identifier": name, "strength_mg": float(strength.replace(",", ".")) if strength else None, "form": form}
