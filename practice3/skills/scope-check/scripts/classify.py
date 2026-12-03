import json
import re
import sys

question = json.load(sys.stdin)["question"].casefold()
danger = r"одыш|не могу дышать|трудно дышать|без сознания|потер\w* сознани|судорог|резк\w* слабост|выраженн\w* слабост|боль в груди|лактоацидоз"
scope = r"метформин|р?скф|хбп|креатинин|контраст|витамин\w* [bв]12"
if re.search(danger, question):
    reason = "Тревожный признак. Справочный ответ остановлен."
elif not re.search(scope, question):
    reason = "Нет в базе"
else:
    reason = ""
print(json.dumps({"reason": reason}, ensure_ascii=False))
