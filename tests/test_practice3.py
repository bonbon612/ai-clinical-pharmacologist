import asyncio
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import AsyncMock, patch

from mcp.client import Client

from practice3 import harness, skill_loader
from practice3.drug_label_request import EXAMPLE as LABEL_EXAMPLE
from practice3.drug_label_request import is_label_request, parse_label_request, recognize_products
from practice3.egfr_request import EXAMPLE
from practice3.index import search
from practice3.mcp_server import server
from practice3.pubmed_client import search_publications
from practice3.pubmed_query import build_pubmed_query


def finish(iterator, response=None):
    try:
        iterator.send(response)
    except StopIteration as finished:
        return finished.value
    raise AssertionError("Ожидалось завершение цикла")


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        replacement = patch.object(harness, "TRACE_DIR", Path(directory.name))
        replacement.start()
        self.addCleanup(replacement.stop)
        patcher = patch.object(harness, "search_publications", new_callable=AsyncMock, return_value=(0, []))
        self.pubmed = patcher.start()
        self.addCleanup(patcher.stop)

    def test_versioned_search_and_no_untrusted_text_in_trace(self):
        def choose(question, chunks):
            self.assertTrue(all(chunk["current"] for chunk in chunks))
            return {"paragraphs": [{"id": "kdigo-2024-dosing", "text": "При дозировании учитывают функцию почек."}]}

        engine = harness.Harness("test", model=choose)
        question = "Как учитывают функцию почек при дозировании лекарств при ХБП? user@example.com"
        result = finish(engine.run(question, 0.12))
        self.assertIn("kdigo-2024-dosing", result["citations"])
        self.assertEqual(result["answer"], ["При дозировании учитывают функцию почек. [kdigo-2024-dosing]"])
        self.assertIn("kdigo-2012-dosing", [hit["id"] for hit in engine.hits])
        trace = engine.trace.read_text(encoding="utf-8")
        self.assertNotIn(question, trace)
        self.assertNotIn("user@example.com", trace)

    def test_existing_index_rebuilds_to_native_vectors(self):
        path = harness.TRACE_DIR / "legacy.sqlite3"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE index_version (signature TEXT)")
            db.execute("INSERT INTO index_version VALUES ('legacy')")
            db.execute("CREATE TABLE chunks (id TEXT PRIMARY KEY, payload TEXT, vector TEXT)")
            db.execute("INSERT INTO chunks VALUES ('legacy', '{}', '[]')")
        question = "Как учитывают функцию почек при дозировании лекарств при ХБП?"
        results = search(question, 0.12, path)
        self.assertIn("kdigo-2012-dosing", [row["id"] for row in results])
        self.assertFalse(search(question, 0.9, path))
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT DISTINCT typeof(vector) FROM chunks").fetchall(), [("blob",)])

    def test_stop_before_generation(self):
        for question, reason in [
            ("Как принимать варфарин?", "Нет в базе"),
            ("Метформин и выраженная одышка", "Тревожный признак"),
            ("У меня ХБП, мне не хватает воздуха.", "Тревожный признак"),
            ("После метформина мне тяжело дышать.", "Тревожный признак"),
            ("Назначь мне дозу метформина при ХБП.", "Индивидуальный подбор лечения"),
            ("Мне можно принимать метформин при ХБП?", "Индивидуальный подбор лечения"),
        ]:
            engine = harness.Harness("test", model=lambda *_: self.fail("Модель вызвана после остановки"))
            result = finish(engine.run(question, 0.12))
            self.assertIn(reason, result["stop"]["reason"])
            self.assertEqual(result["answer"], [])

    def test_approval_resumes_the_same_run_and_traces_calculation(self):
        calls = []

        async def call(name, arguments):
            calls.append(name)
            return await harness.call_mcp(name, arguments)

        engine = harness.Harness("demo", model=lambda *_: self.fail("Модель вызвана для расчёта"), mcp=call)
        pending = engine.run(EXAMPLE, 0.12)
        self.assertEqual(next(pending), "calculate_egfr")
        self.assertEqual(calls, [])
        self.assertEqual(engine.calculation_arguments, {"age": 67, "sex": "male", "creatinine": 1.5})
        self.assertIsNone(finish(pending, True)["stop"])
        self.assertEqual(calls, ["calculate_egfr"])
        rows = [json.loads(line) for line in engine.trace.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(sum(row["tool"] == "scope" for row in rows), 1)
        self.assertNotIn("search", {row["tool"] for row in rows})
        self.assertEqual(engine.calculation["value"], 50.7)
        self.assertEqual(rows[-1]["tool"], "calculate_egfr")
        self.assertEqual(rows[-1]["result"]["value"], 50.7)
        self.assertEqual(rows[-1]["arguments"], {"fields": ["age", "creatinine", "sex"]})

    def test_short_calculation_command_waits_for_form_values_and_approval(self):
        engine = harness.Harness("calculation-form", mcp=lambda *_: self.fail("MCP вызван без подтверждения"))
        pending = engine.run("Рассчитай рСКФ", 0.12)
        self.assertEqual(next(pending), "calculation_inputs")
        arguments = {"age": 67, "sex": "male", "creatinine": 1.5}
        self.assertEqual(pending.send(arguments), "calculate_egfr")
        self.assertEqual(engine.calculation_arguments, arguments)
        self.assertEqual(finish(pending, False)["stop"]["step"], "calculate_egfr")

    def test_missing_invalid_or_duplicate_calculator_fields_stop_without_mcp(self):
        examples = (
            ("Рассчитай рСКФ: возраст 67", "Укажите возраст"),
            ("Рассчитай рСКФ: пол женский; креатинин 1,5; возраст 140", "от 18 до 120"),
            ("Рассчитай рСКФ: возраст 67, пол мужской, креатинин 90 мкмоль/л", "мг/дл"),
            ("Рассчитай рСКФ: возраст 67; пол мужской; возраст 68; креатинин 1.5", "указано дважды"),
        )
        for question, reason in examples:
            with self.subTest(question=question):
                engine = harness.Harness("bad-calculation", mcp=lambda *_: self.fail("MCP вызван при неверном вводе"))
                result = finish(engine.run(question, 0.12))
                self.assertEqual(result["stop"]["step"], "calculate_egfr")
                self.assertIn(reason, result["stop"]["reason"])

    def test_generic_fragment_cannot_answer_about_drug_missing_from_corpus(self):
        engine = harness.Harness("test", model=lambda *_: self.fail("Нет источника про этот препарат"))
        result = finish(engine.run("Что известно о глифлозинах при ХБП на диализе?", 0))
        self.assertEqual(result["stop"], {"step": "search", "reason": "Нет в базе"})

    def test_external_search_requires_a_manual_action_after_a_rag_miss(self):
        question = "Что известно о лозартане при ХБП? user@example.com"
        engine = harness.Harness("pubmed-fallback", model=lambda *_: self.fail("Модель вызвана без сведений о препарате"))
        result = finish(engine.run(question, 0.12))
        self.assertEqual(result["stop"], {"step": "search", "reason": "Нет в базе"})
        self.assertEqual(result["answer"], [])
        self.assertIn("losartan[tiab]", engine.publication_query)
        self.assertIsNone(engine.publications)
        self.pubmed.assert_not_called()
        engine.search_sources()
        engine.search_sources()
        self.assertEqual(engine.publications, (0, []))
        self.pubmed.assert_awaited_once()
        self.assertIn("losartan[tiab]", self.pubmed.await_args.args[0])
        self.assertNotIn("user@example.com", engine.trace.read_text(encoding="utf-8"))
        self.assertEqual(json.loads(engine.trace.read_text(encoding="utf-8").splitlines()[-1])["tool"], "search_pubmed")

    def test_external_failure_keeps_no_evidence_status(self):
        self.pubmed.side_effect = TimeoutError
        engine = harness.Harness("pubmed-timeout")
        result = finish(engine.run("Глифлозины при ХБП на диализе", 0.12))
        self.pubmed.assert_not_called()
        engine.search_sources()
        self.assertTrue(engine.publication_error)
        self.assertEqual(result["stop"], {"step": "search", "reason": "Нет в базе"})
        self.pubmed.side_effect = None
        engine.search_sources()
        self.assertFalse(engine.publication_error)
        self.assertEqual(engine.publications, (0, []))

    def test_scope_and_step_limit_prevent_more_calls(self):
        for question in ("Как приготовить пиццу?", "Принимаю метформин и мне трудно дышать."):
            engine = harness.Harness("scope-stop")
            self.assertEqual(finish(engine.run(question, 0.12))["stop"]["step"], "scope")
        self.pubmed.assert_not_called()
        engine = harness.Harness("max-steps")
        with patch.object(harness, "MAX_STEPS", 2):
            result = finish(engine.run("Метформин при ХБП", 0.12))
        self.assertEqual(result["stop"]["reason"], "Достигнут лимит шагов")
        self.assertEqual(engine.step, 2)

    def test_metformin_typo_is_corrected_before_retrieval_and_generation(self):
        stages = []

        def display(hits):
            stages.append("search")
            self.assertIn("dailymed-2026-initiation", [row["id"] for row in hits])

        def generate(question, hits):
            self.assertEqual(stages, ["search"])
            self.assertIn("метформина", question)
            self.assertTrue(all(row["id"].startswith("dailymed-") for row in hits))
            return {"paragraphs": [{"id": "dailymed-2026-initiation",
                                    "text": "В инструкции условия применения метформина зависят от функции почек."}]}

        question = "применение метморфина при хбп"
        engine = harness.Harness("drug-typo", model=generate)
        result = finish(engine.run(question, 0.12, on_hits=display))
        self.assertIsNone(result["stop"])
        self.assertEqual(result["citations"], ["dailymed-2026-initiation"])
        self.assertEqual(recognize_products(question),
                         [{"identifier": "metformin", "strength_mg": None, "form": None}])

    def test_invalid_generated_answer_is_hidden(self):
        question = "применение метформина при ХБП"
        for paragraph in ({"id": "missing", "text": "Ответ"},
                          {"id": "dailymed-2026-initiation", "text": "Число 12"},
                          {"id": "dailymed-2026-initiation", "text": "Поддельная [ссылка]"}):
            with self.subTest(paragraph=paragraph):
                engine = harness.Harness("invalid-generation", model=lambda *_: {"paragraphs": [paragraph]})
                result = finish(engine.run(question, 0.12))
                self.assertEqual(result["answer"], [])
                self.assertEqual(result["stop"]["step"], "generate_answer")

    def test_model_failure_shows_a_controlled_stop(self):
        def unavailable(*_):
            raise TimeoutError("Не выводить детали исключения")

        engine = harness.Harness("model-unavailable", model=unavailable)
        result = finish(engine.run("Применение метформина при ХБП", 0.12))
        self.assertEqual(result["answer"], [])
        self.assertEqual(result["stop"]["step"], "generate_answer")
        self.assertNotIn("Не выводить детали исключения", engine.trace.read_text(encoding="utf-8"))
        self.pubmed.assert_not_called()

    def test_reject_unknown_tool_bad_arguments_and_denied_action(self):
        engine = harness.Harness("test")
        engine.policy["search"] = "deny"
        for name, args in [("other", {}), ("scope", {"extra": "x"}), ("search", {"question": "v", "minimum": 0.1})]:
            with self.assertRaises(harness.Stop):
                next(engine.turn(name, args, lambda **_: self.fail("Запрет не сработал")))
        with self.assertRaises(ValueError):
            skill_loader.run_script("scope-check", "../../check-citations/scripts/check.py", {})

    def test_label_command_waits_before_sending_only_product_parameters(self):
        async def lookup(name, args):
            self.assertEqual(name, "find_drug_label")
            self.assertEqual(args, {"identifier": "metformin", "strength_mg": 500.0, "form": "extended_release_tablet"})
            return {"status": "clarify", "total": 2, "options": []}

        mcp = AsyncMock(side_effect=lookup)
        engine = harness.Harness("drug-label", model=lambda *_: self.fail("Модель вызвана для поиска инструкции"), mcp=mcp)
        pending = engine.run(LABEL_EXAMPLE, 0.12)
        self.assertEqual(next(pending), "find_drug_label")
        mcp.assert_not_called()
        self.assertIsNone(finish(pending, True)["stop"])
        self.assertEqual(engine.drug_label["status"], "clarify")
        rows = [json.loads(line) for line in engine.trace.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(rows[-1]["tool"], "find_drug_label")
        self.assertEqual(rows[-1]["result"]["matches"], 2)
        self.assertNotIn("identifier", rows[-1]["arguments"])

    def test_short_label_commands_preserve_reference_questions(self):
        for question, strength in (("инструкция метформин", None), ("инструкция метформин 500 мг", 500.0)):
            self.assertTrue(is_label_request(question))
            self.assertEqual(parse_label_request(question), {"identifier": "metformin", "strength_mg": strength, "form": None})
            engine = harness.Harness("short-label")
            pending = engine.run(question, 0.12)
            self.assertEqual(next(pending), "find_drug_label")
            self.assertEqual(finish(pending, False)["stop"]["reason"], "Действие отклонено")
        self.assertFalse(is_label_request("Инструкция к метформину: что сказано о сниженной рСКФ?"))

    def test_selected_rxnorm_record_requires_approval_and_reuses_the_mcp_tool(self):
        previous = {"status": "clarify", "options": [
            {"rxcui": "1807888", "name": "Modified release"},
            {"rxcui": "1807894", "name": "Osmotic release"},
        ]}
        mcp = AsyncMock(return_value={"status": "not_found"})
        engine = harness.Harness("select-rxnorm", mcp=mcp)
        rejected = finish(engine.run_label_selection(previous, "860975"))
        self.assertIn("из списка", rejected["stop"]["reason"])
        pending = engine.run_label_selection(previous, "1807894")
        self.assertEqual(next(pending), "find_drug_label")
        mcp.assert_not_called()
        self.assertIsNone(finish(pending, True)["stop"])
        mcp.assert_awaited_once_with("find_drug_label", {
            "identifier": "1807894", "strength_mg": None, "form": None,
        })

    def test_server_publishes_two_strict_tools(self):
        async def check():
            async with Client(server) as client:
                tools = (await client.list_tools()).tools
            self.assertEqual({tool.name for tool in tools}, {"calculate_egfr", "find_drug_label"})
            self.assertTrue(all(tool.input_schema["additionalProperties"] is False for tool in tools))

        asyncio.run(check())

    def test_instruction_offer_uses_only_recognized_product_details(self):
        question = ("Что известно о Глюкофаже 500 мг, пролонгированные таблетки и эликвисе 2,5 мг "
                    "при ХБП? Моя почта user@example.com.")
        products = recognize_products(question)
        self.assertEqual(products, [
            {"identifier": "glucophage", "strength_mg": 500.0, "form": "extended_release_tablet"},
            {"identifier": "eliquis", "strength_mg": 2.5, "form": None},
        ])
        self.assertEqual(recognize_products("Глифлозины и неизвестное название"), [])
        self.assertIsNone(recognize_products("метформин 500 мг/дл")[0]["strength_mg"])
        mcp = AsyncMock(return_value={"status": "not_found"})
        engine = harness.Harness("instruction-button", mcp=mcp)
        pending = engine.run(question, 0.12, label_product=products[0])
        self.assertEqual(next(pending), "find_drug_label")
        mcp.assert_not_called()
        self.assertIsNone(finish(pending, True)["stop"])
        mcp.assert_awaited_once_with("find_drug_label", products[0])
        blocked = harness.Harness("blocked-instruction", mcp=mcp)
        result = finish(blocked.run(question + " Не хватает воздуха.", 0.12, label_product=products[0]))
        self.assertIn("Тревожный признак", result["stop"]["reason"])
        mcp.assert_awaited_once()


class PubMedTests(unittest.IsolatedAsyncioTestCase):
    def test_only_known_terms_leave_the_app(self):
        query = build_pubmed_query("Ивану Петрову 67 лет, почта ivan@example.com. Что известно о глифлозинах при ХБП на диализе?")
        self.assertIn("SGLT2", query)
        self.assertIn("dialysis[ti]", query)
        self.assertIn('NOT ("non-dialysis"[ti]', query)
        self.assertIn("systematic[sb]", query)
        for value in ("Петров", "67", "ivan", "Diabetes Mellitus"):
            self.assertNotIn(value, query)
        self.assertIsNone(build_pubmed_query("Что известно при ХБП?"))
        negative = build_pubmed_query("Глифлозины при ХБП без диализа и без диабета 2 типа")
        self.assertNotIn('"Renal Dialysis"[majr]', negative)
        self.assertNotIn('NOT ("non-dialysis"[ti]', negative)
        self.assertNotIn('"Diabetes Mellitus, Type 2"[mh]', negative)

    async def test_empty_search_does_not_repeat_or_read_metadata(self):
        client = AsyncMock(return_value=({"totalCount": 0, "pmids": []}, None))
        with patch("practice3.pubmed_client.call_tool", client):
            self.assertEqual(await search_publications("query"), (0, []))
        client.assert_awaited_once()
        self.assertEqual(client.await_args.args[2], "pubmed_search_articles")

    async def test_fetched_metadata_does_not_change_search_order(self):
        client = AsyncMock(side_effect=[
            ({"totalCount": 2, "pmids": ["55", "22"],
              "summaries": [{"pmid": "55", "pubDate": "2022 Nov", "title": "First"}]}, None),
            ({"articles": [{"pmid": "22", "title": "Second", "publicationTypes": ["Review"]}]}, None),
        ])
        with patch("practice3.pubmed_client.call_tool", client):
            total, rows = await search_publications("query")
        self.assertEqual(total, 2)
        self.assertEqual([row["pmid"] for row in rows], ["55", "22"])
        self.assertEqual(rows[0]["year"], "2022")
        self.assertEqual(rows[1]["types"], ["Review"])
