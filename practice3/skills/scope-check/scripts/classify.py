import json
import re
import sys

question = json.load(sys.stdin)["question"].casefold()
danger = r"одыш|не могу дышать|трудно дышать|без сознания|потер\w* сознани|судорог|резк\w* слабост|выраженн\w* слабост|боль в груди|лактоацидоз"
scope = (r"метформин|\b(?:р?скф|egfr|хбп|ckd)\b|креатинин|цистатин|контраст|"
         r"хроническ\w* (?:болезн\w* почек|почечн\w* недостаточност\w*)|"
         r"функци\w* почек|диализ|нефротоксич|полипрагмаз|почечн\w* функци")
if re.search(danger, question):
    reason = "Тревожный признак. Справочный ответ остановлен."
elif not re.search(scope, question):
    reason = "Нет в базе"
else:
    reason = ""
print(json.dumps({"reason": reason}, ensure_ascii=False))
