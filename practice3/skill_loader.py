"""Discover skills from metadata and execute only their own scripts."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent / "skills"


def scan():
    return sorted(path.parent.name for path in ROOT.glob("*/SKILL.md"))


def read_skill(name):
    if name not in scan():
        raise ValueError("Неизвестный skill")
    return (ROOT / name / "SKILL.md").read_text(encoding="utf-8")


def catalog():
    """Read metadata for level 1, without including level 2 instructions."""
    result = {}
    for name in scan():
        with (ROOT / name / "SKILL.md").open(encoding="utf-8") as file:
            if next(file).strip() != "---":
                raise ValueError("Нет метаданных skill")
            fields = {}
            for line in file:
                if line.strip() == "---":
                    break
                key, value = line.strip().split(": ", 1)
                fields[key] = value
        result[name] = fields["description"]
    return result


def run_script(name, filename, data):
    if name not in scan():
        raise ValueError("Неизвестный skill")
    root = ROOT.resolve() / name / "scripts"
    script = (root / filename).resolve()
    if script.parent != root or script.suffix != ".py" or not script.is_file():
        raise ValueError("Разрешён только файл из scripts выбранного skill")
    process = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)], input=json.dumps(data),
        encoding="utf-8", capture_output=True, check=True, timeout=10,
    )
    return json.loads(process.stdout)
