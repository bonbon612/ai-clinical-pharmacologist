"""Parse label commands and recognize drug names from a fixed vocabulary."""
import re

COMMAND = re.compile(r"^\s*найди(?:те)?\s+инструкцию(?:\s+(?:к|для|на))?(?=$|[\s:])", re.I)
SHORT_COMMAND = re.compile(r"^\s*инструкция(?:\s+(?:к|для|на))?(?=$|[\s:])", re.I)
RXCUI = re.compile(r"rxcui\s*[:=]?\s*([0-9]{1,12})")
PRODUCT = re.compile(
    r"([a-zа-я][a-zа-я0-9-]{1,79})(?:\s+([0-9]+(?:[.,][0-9]+)?)\s*(?:мг|mg))?"
    r"(?:[\s,;]+([^,;]+))?",
)
EXAMPLE = "Найди инструкцию к метформину 500 мг, пролонгированные таблетки"
RUSSIAN_NAMES = {
    "метформин": "metformin", "ибупрофен": "ibuprofen", "парацетамол": "acetaminophen",
    "аспирин": "aspirin", "амоксициллин": "amoxicillin", "омепразол": "omeprazole",
    "аторвастатин": "atorvastatin", "лозартан": "losartan", "семаглутид": "semaglutide",
    "апиксабан": "apixaban", "варфарин": "warfarin", "дапаглифлозин": "dapagliflozin",
    "эмпаглифлозин": "empagliflozin", "финеренон": "finerenone",
    "глюкофаж": "glucophage", "джардинс": "jardiance", "эликвис": "eliquis",
    "форсига": "farxiga", "форсигу": "farxiga", "форсиге": "farxiga",
    "форсиги": "farxiga", "форсигой": "farxiga",
}
DRUG_NAMES = re.compile(
    r"\b(?:" + "|".join(re.escape(name) for name in RUSSIAN_NAMES) +
    r")(?:ом|ем|а|у|е)?\b|" +
    r"\b(?:" + "|".join(sorted(set(RUSSIAN_NAMES.values()) | {"paracetamol", "forxiga"})) + r")\b"
)
ENGLISH_ALIASES = {"paracetamol": "acetaminophen", "forxiga": "farxiga"}
STRENGTH = re.compile(r"\s+([0-9]+(?:[.,][0-9]+)?)\s*(?:мг|mg)\b(?!\s*/)")
FORMS = {
    "extended_release_tablet": (
        r"(?:пролонгированн\w* таблет\w*|таблет\w*(?: с)? пролонгированн\w* высвобождени\w*|"
        r"пролонгированн\w* высвобождени\w*|(?:extended[- ]release(?: tablets?)?|er|xr))"
    ),
    "immediate_release_tablet": (
        r"(?:обычн\w* таблет\w*|(?:таблет\w*(?: с)? )?(?:обычн\w*|немедленн\w*) высвобождени\w*|"
        r"immediate[- ]release(?: tablets?)?|ir)"
    ),
    "tablet": r"(?:таблет\w*|(?:oral )?tablets?)",
    "capsule": r"(?:капсул\w*|(?:oral )?capsules?)",
}


def _form(text):
    return next((key for key, pattern in FORMS.items() if text and re.fullmatch(pattern, text)), None)


def _identifier(name):
    if name.isascii():
        return ENGLISH_ALIASES.get(name, name)
    return next(
        (value for alias, value in RUSSIAN_NAMES.items()
         if re.fullmatch(re.escape(alias) + r"(?:ом|ем|а|у|е)?", name)), None,
    )


def _strength(value):
    return float(value.replace(",", ".")) if value else None


def normalize_drug_spelling(question):
    """Correct a known spelling variant while preserving the Russian ending."""
    return re.sub(r"\bметморфин(?=(?:ом|а|у|е)?\b)", "метформин", question, flags=re.I)


def recognize_products(question):
    """Offer one lookup per known name and its adjacent product details."""
    question = " ".join(normalize_drug_spelling(question).casefold().replace("ё", "е").split())
    products = {}
    for match in DRUG_NAMES.finditer(question):
        identifier = _identifier(match[0])
        tail = question[match.end():]
        dose = STRENGTH.match(tail)
        strength = _strength(dose[1]) if dose else None
        if strength is not None and not 0 < strength <= 100000:
            strength = None
        if dose:
            tail = tail[dose.end():]
        form = next(
            (key for key, pattern in FORMS.items()
             if re.match(r"[\s,]+(?:" + pattern + r")\b", tail)), None,
        )
        products[(identifier, strength, form)] = {
            "identifier": identifier, "strength_mg": strength, "form": form,
        }
    return list(products.values())


def _command_text(question):
    question = normalize_drug_spelling(question)
    explicit = COMMAND.match(question)
    command = explicit or SHORT_COMMAND.match(question)
    if not command:
        return None
    text = " ".join(question[command.end():].casefold().replace("ё", "е").split()).strip(" :,.!?")
    if explicit or not text or RXCUI.fullmatch(text):
        return text
    # A question about the contents of an instruction still goes to RAG.
    product = PRODUCT.fullmatch(text)
    if product and (not product[3] or _form(product[3])):
        return text
    return None


def is_label_request(question):
    return _command_text(question) is not None


def parse_label_request(question):
    text = _command_text(question)
    if text is None:
        raise ValueError(f"Пример запроса: {EXAMPLE}")
    direct = RXCUI.fullmatch(text)
    if direct:
        return {"identifier": direct[1], "strength_mg": None, "form": None}
    product = PRODUCT.fullmatch(text)
    if not product:
        raise ValueError(f"Укажите название препарата, при необходимости дозировку и форму. Пример: {EXAMPLE}")
    name, strength, form_text = product.groups()
    name = _identifier(name)
    if name is None:
        raise ValueError("Укажите международное название препарата латиницей или его RxCUI.")
    form = _form(form_text)
    if form_text and not form:
        raise ValueError("Уточните форму: обычные таблетки, пролонгированные таблетки или капсулы.")
    return {"identifier": name, "strength_mg": _strength(strength), "form": form}
