"""Parse only explicitly named calculator arguments from a chat command."""
import re

COMMAND = re.compile(r"^\s*рассчитай(?:те)?\s+(?:учебную\s+)?р?скф(?=$|[\s:;,.!?])", re.I)
EXAMPLE = "Рассчитай рСКФ: возраст 67; пол мужской; креатинин 1,5 мг/дл"
FIELD = re.compile(r"^(возраст|пол|креатинин)\b\s*[:=]?\s*(.*)$")
SEX_VALUES = {"мужской": "male", "мужчина": "male", "женский": "female", "женщина": "female"}


def is_calculation_request(question):
    return bool(COMMAND.match(question))


def is_calculation_form_request(question):
    command = COMMAND.match(question)
    return bool(command and not question[command.end():].strip(" :;,.!?\t\r\n"))


def parse_calculation_request(question):
    command = COMMAND.match(question)
    if not command:
        raise ValueError(f"Для расчёта отправьте: {EXAMPLE}")
    text = " ".join(question[command.end():].casefold().split()).strip(" :;,.!?")
    # Split at named fields so the comma in «1,5» stays part of the number.
    parts = re.split(r"(?:[;,]\s*|\s+)(?=(?:возраст|пол|креатинин)\b)", text)
    fields = {}
    for part in parts:
        match = FIELD.fullmatch(part)
        if not match:
            raise ValueError(f"Укажите возраст, пол и креатинин. Пример: {EXAMPLE}")
        key, value = match.groups()
        if key in fields:
            raise ValueError(f"Поле «{key}» указано дважды.")
        fields[key] = value
    if fields.keys() != {"возраст", "пол", "креатинин"}:
        raise ValueError(f"Укажите возраст, пол и креатинин. Пример: {EXAMPLE}")

    return parse_calculation_fields(fields["возраст"], fields["пол"], fields["креатинин"])


def parse_calculation_fields(age_text, sex_text, creatinine_text):
    age = re.fullmatch(r"([0-9]{1,3})(?:\s+(?:лет|года?|г\.))?", age_text.strip().casefold())
    if not age:
        raise ValueError("Укажите возраст целым числом в годах.")
    sex = SEX_VALUES.get(sex_text.strip().casefold())
    if sex is None:
        raise ValueError("Укажите пол: мужской или женский.")
    creatinine = re.fullmatch(r"([0-9]{1,3}(?:[.,][0-9]+)?)(?:\s*мг\s*/\s*дл)?", creatinine_text.strip().casefold())
    if not creatinine:
        raise ValueError("Укажите креатинин числом в мг/дл, например 1,5 мг/дл.")
    return {
        "age": int(age[1]),
        "sex": sex,
        "creatinine": float(creatinine[1].replace(",", ".")),
    }
