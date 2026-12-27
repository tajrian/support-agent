"""Needs Postgres. The real connection code, talking to stand-ins for Claude and Gemini."""
import asyncio
import json
import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from app import ai
from tests.test_webhook import Service, event, says

GOOD = says("We are open every day.", "none", None)


class Provider(BaseHTTPRequestHandler):
    """Answers like both services. `server.mode` says what goes wrong."""

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.seen.append((self.path, dict(self.headers), body))
        mode = self.server.mode
        if mode == "slow":
            time.sleep(1)
        text = {"nonsense": "Sure!"}.get(mode, GOOD)
        if self.path == "/v1/messages":
            answer = {"id": "m", "type": "message", "role": "assistant", "model": body["model"],
                      "content": [{"type": "thinking", "thinking": "", "signature": "x"},
                                  {"type": "text", "text": text}],
                      "stop_reason": "refusal" if mode == "refuses" else "end_turn",
                      "stop_sequence": None,
                      "usage": {"input_tokens": 2000, "output_tokens": 400}}
        else:
            answer = {"status": "incomplete" if mode == "refuses" else "completed",
                      "steps": [{"type": "thought", "signature": "x"},
                                {"type": "model_output",
                                 "content": [{"type": "text", "text": text}]}],
                      "usage": {"total_input_tokens": 2000, "total_output_tokens": 300,
                                "total_thought_tokens": 100}}
        data = json.dumps(answer).encode()
        try:
            self.send_response(500 if mode == "down" else 200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except OSError:
            pass  # we stopped waiting

    def log_message(self, *_):
        pass


class RealConnection(Service):
    start_without_ai = False

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.claude, self.gemini = self.provider(), self.provider()
        self.ask = ai.connect([ai.claude("test-key-1", self.url(self.claude)),
                               ai.gemini("test-key-2", self.url(self.gemini))], seconds=0.4)
        await self.start(ai=self.ask)

    def provider(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
        server.mode, server.seen = "ok", []
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    @staticmethod
    def url(server):
        return f"http://127.0.0.1:{server.server_port}"

    def calls(self):
        return self.conn.execute("SELECT model, result FROM ai_calls ORDER BY id").fetchall()

    async def test_claude_answers_and_gemini_is_not_asked(self):
        result = (await self.send(event(text="When are you open?"))).json()
        self.assertEqual(result["reply"], "We are open every day.")
        self.assertEqual(result["action"]["ai_model"], "claude-haiku-5-5")
        self.assertEqual((len(self.claude.seen), len(self.gemini.seen)), (1, 0))
        # 2,000 tokens in and 400 out
        self.assertEqual(float(self.conn.execute("SELECT sum(usd) FROM ai_calls").fetchone()[0]),
                         0.0004)

    async def test_gemini_answers_when_claude_does_not(self):
        for n, (mode, result) in enumerate([("down", "failed"), ("slow", "slow"),
                                            ("nonsense", "nonsense"), ("refuses", "failed")], 1):
            with self.subTest(mode):
                self.conn.execute("DELETE FROM ai_calls")
                await self.start(ai=ai.connect(
                    [ai.claude("k", self.url(self.claude)), ai.gemini("k", self.url(self.gemini))],
                    seconds=0.4))
                self.claude.mode = mode
                body = (await self.send(event(f"m{n}", n, "When are you open?"))).json()
                self.assertEqual(body["reply"], "We are open every day.")
                self.assertEqual(body["action"]["ai_model"], "gemini-3.1-flash-lite")
                self.assertEqual(self.calls(), [("claude-haiku-5-5", result),
                                                ("gemini-3.1-flash-lite", "ok")])

    async def test_both_down_still_answers_an_order_status_and_a_person_gets_the_rest(self):
        self.claude.mode = self.gemini.mode = "down"
        status = (await self.send(event("a", 1, "ORD-2001 status?"))).json()
        self.assertEqual((status["action"]["type"], status["action"]["ai_problems"]),
                         ("order_lookup", ["ai_failed"]))
        cancel = (await self.send(event("b", 2, "cancel ORD-2001"))).json()
        self.assertEqual(cancel["action"]["type"], "handover")
        self.assertEqual(self.cases(), [("assistant_could_not_answer",)])

    async def test_an_ai_that_keeps_failing_is_left_alone_for_a_while(self):
        self.claude.mode = "down"
        for n in range(1, 6):
            await self.send(event(f"m{n}", n, "When are you open?"))
        self.assertEqual((len(self.claude.seen), len(self.gemini.seen)), (3, 5))

    async def test_a_rush_waits_its_turn_and_nobody_is_refused(self):
        now, most = 0, 0

        async def busy(prompt):
            nonlocal now, most
            now, most = now + 1, max(most, now + 1)
            await asyncio.sleep(0.02)
            now -= 1
            return GOOD, 1, 1
        ask = ai.connect([ai.Model("a", 1, 1, busy)], seconds=2, at_once=5)
        answers = await asyncio.gather(*(ask({"system": "", "user": ""}) for _ in range(30)))
        self.assertEqual((most, {a.text for a in answers}), (5, {GOOD}))

    async def test_waiting_in_line_is_not_a_failure_and_costs_nothing(self):
        asked = []

        async def stuck(prompt):
            asked.append("a")
            await asyncio.sleep(5)

        async def fine(prompt):
            return GOOD, 1, 1
        ask = ai.connect([ai.Model("a", 1, 1, stuck), ai.Model("b", 1, 1, fine)],
                         seconds=0.1, at_once=1)
        prompt = {"system": "", "user": ""}
        first = asyncio.create_task(ask(prompt))
        await asyncio.sleep(0.004)  # so the place comes free just before the second gives up
        answers = [await ask(prompt), await first]
        self.assertEqual([a.text for a in answers], [GOOD, GOOD])
        self.assertIn(["b"], [[c.model for c in a.calls] for a in answers])
        self.assertEqual(len(asked), 1)

    async def test_no_ai_is_called_after_the_daily_limit(self):
        await self.send(event("a", 1, "When are you open?"))
        self.conn.execute("UPDATE ai_calls SET usd = 1")
        result = (await self.send(event("b", 2, "When are you open?"))).json()
        self.assertEqual(result["action"]["ai_problems"], ["daily_limit"])
        self.assertEqual(len(self.claude.seen), 1)
        self.conn.execute("UPDATE ai_calls SET at = at - interval '1 day'")
        await self.send(event("c", 3, "When are you open?"))
        self.assertEqual(len(self.claude.seen), 2)

    async def test_a_failed_call_counts_towards_the_limit(self):
        self.claude.mode = self.gemini.mode = "down"
        await self.send(event(text="When are you open?"))
        self.assertTrue(all(usd > 0 for usd, in self.conn.execute("SELECT usd FROM ai_calls")))

    async def test_what_is_sent(self):
        self.claude.mode = "down"
        await self.send(event(text="When are you open?"))
        (path, headers, body), = self.claude.seen
        headers = {k.lower(): v for k, v in headers.items()}
        self.assertEqual((path, headers["authorization"]), ("/v1/messages", "Bearer test-key-1"))
        self.assertEqual(body["output_config"]["format"]["schema"], ai.SCHEMA)
        (path, headers, body), = self.gemini.seen
        headers = {k.lower(): v for k, v in headers.items()}
        self.assertEqual((path, headers["x-goog-api-key"]), ("/v1beta/interactions", "test-key-2"))
        self.assertIs(body["store"], False)
        self.assertNotIn("+8801711000001", json.dumps([self.claude.seen[0][2], body]))


class Settings(unittest.TestCase):
    def test_no_key_means_no_ai(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", "GEMINI_API_KEY": ""}):
            self.assertIsNone(ai.from_settings())


if __name__ == "__main__":
    unittest.main()
