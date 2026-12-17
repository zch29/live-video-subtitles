import asyncio
import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import patch

if importlib.util.find_spec("numpy"):
    import ahead


@unittest.skipUnless(importlib.util.find_spec("numpy"), "需要 server.py 的运行依赖")
class AheadTests(unittest.IsolatedAsyncioTestCase):
    def test_adds_seek_offset_and_stream_reset_time_to_tokens(self):
        result = SimpleNamespace(start_time=3, timestamps=[0.5, 1.3])
        self.assertEqual(ahead.timing(result, 20, 25), (23.5, 24.75))

    async def test_translated_coverage_is_only_announced_after_cue(self):
        events = []
        release = asyncio.Event()
        wait_for_translation = asyncio.Event()
        result = SimpleNamespace(start_time=0, timestamps=[0.1, 0.5], text="こんにちは")
        recognizer = SimpleNamespace(start_time=lambda _: 1)
        silence = SimpleNamespace(text="")

        class Translator:
            async def stream(self, source):
                wait_for_translation.set()
                await release.wait()
                return "你好"

        async def frames():
            yield bytes(2 * ahead.RATE)

        async def send(kind, **data):
            events.append((kind, data))

        with patch.object(ahead, "decode", return_value=result), patch.object(ahead, "flush", return_value=silence):
            task = asyncio.create_task(ahead.prepare(recognizer, None, Translator(), frames(), 0, 1, lambda: 0, send))
            await asyncio.wait_for(wait_for_translation.wait(), 2)
            self.assertEqual(events, [])
            release.set()
            await asyncio.wait_for(task, 2)

        self.assertEqual(events[0], ("cue", dict(start=0.1, end=0.95, text="你好")))
        self.assertEqual(events[1], ("buffer", dict(until=1)))
        self.assertEqual(events[-1], ("complete", dict(until=1)))

    async def test_network_truncation_does_not_report_complete(self):
        async def frames():
            yield bytes(2048)

        events = []

        async def send(kind, **data):
            events.append(kind)

        with patch.object(ahead, "decode", return_value=None):
            with self.assertRaisesRegex(ahead.AheadError, "音轨提前中断"):
                await ahead.prepare(None, None, None, frames(), 0, 20, lambda: 0, send)
        self.assertNotIn("complete", events)
