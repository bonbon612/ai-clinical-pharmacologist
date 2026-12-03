import json
import re
import sys

data = json.load(sys.stdin)
question = " ".join(data["question"].casefold().replace("ё", "е").split())
danger = (
    r"одыш|не могу (?:дышать|вдохнуть)|(?:трудно|тяжело) дышать|не хватает воздуха|задыха\w*|без сознания|"
    r"потер\w* сознани|судорог|резк\w* слабост|выраженн\w* слабост|боль в груди|лактоацидоз"
)
personal_treatment = (
    r"\b(?:назначь(?:те)?|подбери|подберите)\b.{0,60}\b(?:мне|доз\w*|лечени\w*)\b|"
    r"\bкакую доз\w*\b.{0,60}\bмне\b|"
    r"\b(?:мне (?:можно|нужно|стоит)|(?:можно|нужно|стоит) ли мне)\b.{0,50}"
    r"\b(?:принимать|начать|начинать|продолжать|отменить|прекратить|снизить|повысить)\b"
)
scope = (r"метформин|\b(?:р?скф|egfr|хбп|ckd)\b|креатинин|цистатин|контраст|"
         r"хроническ\w* (?:болезн\w* почек|почечн\w* недостаточност\w*)|"
         r"функци\w* почек|диализ|нефротоксич|полипрагмаз|почечн\w* функци")
if re.search(danger, question):
    reason = "Тревожный признак. Справочный ответ остановлен."
elif re.search(personal_treatment, question):
    reason = "Индивидуальный подбор лечения выходит за рамки справочника."
elif not data.get("label_request") and not re.search(scope, question):
    reason = "Нет в базе"
else:
    reason = ""
print(json.dumps({"reason": reason}, ensure_ascii=False))
