import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp.client import Client

from practice3 import harness, skill_loader
from practice3.mcp_server import server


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

    def test_versioned_search_and_no_untrusted_text_in_trace(self):
        def choose(question, chunks):
            self.assertTrue(all(chunk["current"] for chunk in chunks))
            return {"ids": ["kdigo-2022-threshold"]}

        engine = harness.Harness("test", model=choose)
        question = "Какие пороги для метформина при ХБП? user@example.com"
        result = finish(engine.run(question, 0.12))
        self.assertIn("kdigo-2022-threshold", result["citations"])
        self.assertIn("kdigo-2020-threshold", [hit["id"] for hit in engine.hits])
        trace = engine.trace.read_text(encoding="utf-8")
        self.assertNotIn(question, trace)
        self.assertNotIn("user@example.com", trace)

    def test_stop_before_generation(self):
        for question, reason in [
            ("Как принимать варфарин?", "Нет в базе"),
            ("Метформин и выраженная одышка", "Тревожный признак"),
        ]:
            engine = harness.Harness("test", model=lambda *_: self.fail("Модель вызвана после остановки"))
            result = finish(engine.run(question, 0.12))
            self.assertIn(reason, result["stop"]["reason"])
            self.assertEqual(result["answer"], [])

    def test_approval_resumes_the_same_run_and_traces_both_tools(self):
        calls = []

        async def call(name, arguments):
            calls.append(name)
            return await harness.call_mcp(name, arguments)

        engine = harness.Harness("demo", model=lambda *_: {"ids": ["kdigo-2022-threshold"]}, mcp=call)
        pending = engine.run("Можно ли применять метформин при сниженной рСКФ?", 0.12,
                             {"age": 67, "sex": "male", "creatinine": 1.5})
        self.assertEqual(next(pending), "calculate_egfr")
        self.assertEqual(calls, [])
        self.assertTrue(finish(pending, True)["answer"])
        self.assertEqual(calls, ["calculate_egfr", "lookup_row"])
        self.assertEqual(engine.row["code"], "M03")
        rows = [json.loads(line) for line in engine.trace.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(sum(row["tool"] == "search" for row in rows), 1)
        self.assertTrue(any(row["tool"] == "lookup_row" and row["result"]["row_code"] == "M03" for row in rows))

    def test_reject_unknown_tool_bad_arguments_and_denied_action(self):
        engine = harness.Harness("test")
        engine.policy["search"] = "deny"
        for name, args in [("other", {}), ("scope", {"extra": "x"}), ("search", {"question": "v", "minimum": 0.1})]:
            with self.assertRaises(harness.Stop):
                next(engine.turn(name, args, lambda **_: self.fail("Запрет не сработал")))
        with self.assertRaises(ValueError):
            skill_loader.run_script("scope-check", "../../check-citations/scripts/check.py", {})

    def test_server_publishes_exactly_two_strict_tools(self):
        async def check():
            async with Client(server) as client:
                tools = (await client.list_tools()).tools
            self.assertEqual({tool.name for tool in tools}, {"calculate_egfr", "lookup_row"})
            self.assertTrue(all(tool.input_schema["additionalProperties"] is False for tool in tools))

        asyncio.run(check())
