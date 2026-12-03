"""Bounded harness. A suspended Python generator resumes at the approved step."""
import asyncio
import json
import re
import sys
from pathlib import Path

from jsonschema import validate
from jsonschema.exceptions import ValidationError
from mcp import StdioServerParameters
from mcp.client import Client

from . import skill_loader
from .drug_label_request import is_label_request, normalize_drug_spelling, parse_label_request, recognize_products
from .egfr_request import is_calculation_form_request, is_calculation_request, parse_calculation_request
from .index import search
from .model import answer_schema, generate_answer
from .pubmed_client import search_publications
from .pubmed_query import DRUGS, build_pubmed_query, qualifiers_in, terms_in

POLICY = Path(__file__).with_name("policy.json")
TRACE_DIR = Path(__file__).resolve().parents[1] / "data" / "traces"
MAX_STEPS = 12


def schema(**properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


STRING = {"type": "string"}
NUMBER = {"type": "number"}
IDS = {"type": "array", "items": STRING}
REGISTRY = {
    "scan": schema(),
    "catalog": schema(),
    "read_skill": schema(name=STRING),
    "scope": schema(question=STRING, label_request={"type": "boolean"}),
    "search": schema(question=STRING, minimum=NUMBER),
    "search_pubmed": schema(query=STRING),
    "generate_answer": schema(question=STRING, ids=IDS),
    "check_citations": schema(answer=STRING, allowed_ids=IDS),
    "calculate_egfr": schema(age={"type": "integer", "minimum": 18, "maximum": 120},
                             sex={"enum": ["female", "male"]},
                             creatinine={"type": "number", "minimum": 0.2, "maximum": 20}),
    "find_drug_label": schema(
        identifier={"type": "string", "pattern": r"^(?:[a-z][a-z0-9-]{1,79}|[0-9]{1,12})$"},
        strength_mg={"type": ["number", "null"], "exclusiveMinimum": 0, "maximum": 100000},
        form={"enum": [None, "tablet", "immediate_release_tablet", "extended_release_tablet", "capsule"]},
    ),
}


def validate_calculation_arguments(arguments):
    try:
        validate(arguments, REGISTRY["calculate_egfr"])
    except ValidationError as exc:
        raise ValueError("Допустимый возраст — от 18 до 120 лет, креатинин — от 0,2 до 20 мг/дл.") from exc


async def call_mcp(name, args):
    params = StdioServerParameters(command=sys.executable, args=["-m", "practice3.mcp_server"],
                                   cwd=str(POLICY.parent.parent))
    async with Client(params) as client:
        result = await client.call_tool(name, args)
    if result.is_error or not isinstance(result.structured_content, dict):
        raise RuntimeError("Вызов MCP завершился ошибкой")
    return result.structured_content


def after_external_read(value):
    """Trace only structural counts from read results, never their free text."""
    if isinstance(value, (str, list, dict)):
        return {"items": len(value) if not isinstance(value, str) else 1}
    return {}


class Stop(RuntimeError):
    def __init__(self, tool, message):
        self.tool = tool
        super().__init__(message)


class Harness:
    def __init__(self, session, model=generate_answer, mcp=call_mcp, pubmed_search=None):
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", session):
            raise ValueError("Некорректный ID сеанса")
        self.trace = TRACE_DIR / f"practice3-{session}.jsonl"
        self.model, self.mcp = model, mcp
        self.pubmed_search = pubmed_search if pubmed_search is not None else search_publications
        self.policy = json.loads(POLICY.read_text(encoding="utf-8"))
        self.step = 0
        self.hits = []
        self.calculation_arguments = None
        self.calculation = None
        self.drug_label_arguments = None
        self.drug_label = None
        self.publication_query = None
        self.publications = None
        self.publication_error = False
        self.publication_reads = []

    def record(self, tool, args=None, result=None, stop=None):
        self.trace.parent.mkdir(parents=True, exist_ok=True)
        record = {"step": self.step, "tool": tool, "arguments": args, "result": result, "stop_reason": stop}
        with self.trace.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")

    def turn(self, name, args, action, safe=None):
        if self.step >= MAX_STEPS:
            raise Stop(name, "Достигнут лимит шагов")
        self.step += 1
        if name not in REGISTRY:
            raise Stop(name, "Неизвестный инструмент")
        try:
            validate(args, REGISTRY[name])
        except ValidationError:
            raise Stop(name, "Параметры не соответствуют схеме")
        policy = self.policy.get(name, self.policy["_default"])
        if policy == "ask":
            self.record(name, safe, stop="Ожидается подтверждение")
            if not (yield name):
                raise Stop(name, "Действие отклонено")
            if self.step >= MAX_STEPS:
                raise Stop(name, "Достигнут лимит шагов")
            self.step += 1
        elif policy != "allow":
            raise Stop(name, "Действие запрещено")
        try:
            value = action(**args)
        except Exception as exc:
            if name == "find_drug_label":
                raise Stop(name, "Поиск инструкций временно недоступен. Проверьте Node.js и доступ к RxNorm и DailyMed.") from exc
            if name == "search_pubmed":
                raise Stop(name, "Поиск PubMed временно недоступен") from exc
            raise Stop(name, "Шаг завершился ошибкой. Проверьте доступность локальной модели и MCP.") from exc
        summary = after_external_read(value)
        if name == "calculate_egfr":
            summary["value"] = float(value["value"])
        elif name == "check_citations":
            summary["ok"] = bool(value["ok"])
        elif name == "search_pubmed":
            summary.update(total=value[0], shown=len(value[1]), reads=self.publication_reads)
        elif name == "find_drug_label":
            # Keep source text and raw search input out of the trace.
            summary["status"] = value["status"]
            summary["matches"] = value.get("total", 0)
            if value["status"] == "found":
                summary["rxcui"] = value["drug"]["rxcui"]
                summary["set_ids"] = [label["set_id"] for label in value["labels"]]
                if value.get("selection") == "corpus":
                    summary["selection"] = "corpus"
        self.record(name, safe, summary)
        return value

    def calculate(self, arguments):
        """Call the MCP calculator after confirmation in the chat."""
        self.calculation_arguments = arguments
        self.calculation = yield from self.turn(
            "calculate_egfr", arguments,
            lambda **args: asyncio.run(asyncio.wait_for(self.mcp("calculate_egfr", args), timeout=12)),
            {"fields": sorted(arguments)},
        )

    def lookup_label(self, arguments):
        self.drug_label_arguments = arguments
        self.drug_label = yield from self.turn(
            "find_drug_label", arguments,
            lambda **args: asyncio.run(asyncio.wait_for(self.mcp("find_drug_label", args), timeout=26)),
            {key: value for key, value in arguments.items() if key != "identifier"},
        )

    def run_label_selection(self, previous, rxcui):
        """Resolve only a product offered by the preceding instruction search."""
        try:
            if previous["status"] != "clarify" or not any(
                option["rxcui"] == rxcui for option in previous["options"]
            ):
                raise Stop("find_drug_label", "Выберите запись из списка RxNorm.")
            yield from self.lookup_label({"identifier": rxcui, "strength_mg": None, "form": None})
            return {"answer": [], "citations": [], "stop": None}
        except Stop as stop:
            return self.stopped(stop)

    def stopped(self, stop):
        self.step = min(self.step + 1, MAX_STEPS)
        self.record(stop.tool, stop=str(stop))
        return {"answer": [], "citations": [], "stop": {"step": stop.tool, "reason": str(stop)}}

    def search_sources(self):
        """Run the prepared PubMed query after the user presses the search button."""
        if self.publication_query is None or self.publications is not None:
            return
        self.publication_error = False
        self.publication_reads.clear()
        pending = self.turn(
            "search_pubmed", {"query": self.publication_query},
            lambda query: asyncio.run(self.pubmed_search(
                query, on_read=lambda result: self.publication_reads.append(after_external_read(result)),
            )),
            {"query": self.publication_query},
        )
        try:
            next(pending)
            pending.send(True)
        except StopIteration as finished:
            self.publications = finished.value
        except Stop as stop:
            self.publication_error = True
            self.record(stop.tool, stop=str(stop))

    def run(self, question, minimum, *, label_product=None, on_hits=None):
        """Run one question or an instruction lookup selected for that question."""
        try:
            # Load level 1 and read level 2 only for the two fixed workflow steps.
            yield from self.turn("scan", {}, skill_loader.scan)
            yield from self.turn("catalog", {}, skill_loader.catalog)
            for name in ("scope-check", "check-citations"):
                yield from self.turn("read_skill", {"name": name}, skill_loader.read_skill, {"name": name})
            question = normalize_drug_spelling(question)
            label_request = label_product is not None or is_label_request(question)
            scope = yield from self.turn(
                "scope", {"question": question, "label_request": label_request},
                lambda **data: skill_loader.run_script("scope-check", "classify.py", data),
            )
            if scope["reason"]:
                raise Stop("scope", scope["reason"])
            if label_request:
                try:
                    if label_product is None:
                        label_product = parse_label_request(question)
                    elif label_product not in recognize_products(question):
                        raise ValueError("Препарат не распознан в вопросе.")
                except ValueError as exc:
                    raise Stop("find_drug_label", str(exc)) from exc
                yield from self.lookup_label(label_product)
                return {"answer": [], "citations": [], "stop": None}
            if is_calculation_request(question):
                try:
                    if is_calculation_form_request(question):
                        arguments = yield "calculation_inputs"
                        if arguments is None:
                            raise Stop("calculate_egfr", "Расчёт отменён.")
                    else:
                        arguments = parse_calculation_request(question)
                    validate_calculation_arguments(arguments)
                except ValueError as exc:
                    raise Stop("calculate_egfr", str(exc)) from exc
                # The explicit command enters MCP directly. A local calculation
                # neither searches the corpus nor sends its inputs to the model.
                yield from self.calculate(arguments)
                return {"answer": [], "citations": [], "stop": None}
            self.hits = yield from self.turn("search", {"question": question, "minimum": minimum}, search,
                                             {"minimum": minimum})
            if on_hits:
                on_hits(self.hits)
            # A general kidney recommendation cannot ground an answer about
            # a named medicine or a specific population it does not mention.
            required = set(terms_in(question, DRUGS) + qualifiers_in(question))
            current = {}
            for row in self.hits:
                context = f"{row['heading']} {row['text']}"
                covered = set(terms_in(context, DRUGS) + qualifiers_in(context))
                if row["current"] and required <= covered:
                    current[row["id"]] = row
            if not current:
                self.publication_query = build_pubmed_query(question)
                raise Stop("search", "Нет в базе")
            generated = yield from self.turn(
                "generate_answer", {"question": question, "ids": list(current)},
                lambda question, ids: self.model(question, list(current.values())),
                {"ids": list(current)},
            )
            try:
                validate(generated, answer_schema(list(current)))
            except ValidationError:
                raise Stop("generate_answer", "Модель нарушила формат ответа или ссылок")
            paragraphs = generated["paragraphs"]
            if not paragraphs:
                self.publication_query = build_pubmed_query(question)
                raise Stop("generate_answer", "Нет в базе")
            if any(not row["text"].strip() or re.search(r"[\d\[\]]", row["text"]) for row in paragraphs):
                raise Stop("generate_answer", "Ответ модели содержит числа или нарушает формат")
            ids = [row["id"] for row in paragraphs]
            parts = [f"{row['text'].strip()} [{row['id']}]" for row in paragraphs]
            answer = "\n\n".join(parts)
            check = yield from self.turn(
                "check_citations", {"answer": answer, "allowed_ids": list(current)},
                lambda **data: skill_loader.run_script("check-citations", "check.py", data),
                {"selected_ids": ids},
            )
            if not check["ok"]:
                raise Stop("check_citations", "Ссылки не прошли проверку")

            return {"answer": parts, "citations": ids, "stop": None}
        except Stop as stop:
            return self.stopped(stop)
