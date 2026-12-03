import json
import re
import sys

data = json.load(sys.stdin)
found = set(re.findall(r"\[([^\[\]]+)\]", data["answer"]))
print(json.dumps({"ok": bool(found) and found <= set(data["allowed_ids"])}))
