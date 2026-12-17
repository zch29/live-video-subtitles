# /// script
# requires-python = ">=3.11,<3.13"
# dependencies = ["sherpa-onnx==1.13.3", "websockets==14.2", "httpx>=0.27,<1", "numpy>=1.26,<3"]
# ///
"""True incremental Japanese ASR and streamed Chinese translation on localhost."""
import asyncio
import json
import os
import re
import shutil
import time
import urllib.request
import zipfile
from pathlib import Path

import httpx
import numpy as np
import sherpa_onnx
from websockets.asyncio.server import serve

from ahead import handle_ahead
from streaming_logic import common_prefix, is_new_translation, should_enqueue_prefix

PORT = 18765
MODEL = os.environ.get("CAPTION_TRANSLATION_MODEL", "qwen2.5:3b")
MODEL_DIR = Path(__file__).resolve().parent / "models"
ASR_DIR = MODEL_DIR / "nemotron-ja-streaming-int8"
ASR_URL = (
    "https://huggingface.co/youshinh/nemotron-3.5-asr-streaming-0.6b-ja-dialogue-onnx/"
    "resolve/main/nemotron-3.5-asr-streaming-0.6b-ja-dialogue-560ms-int8.zip"
)
FRAME_SAMPLES = 1024  # 64 ms transfer frames
FRAME_BYTES = FRAME_SAMPLES * 2
PROMPT = (
    "你是日语影视字幕翻译器。把输入的日语对白翻译成自然简洁的简体中文。"
    "只输出一句简体中文译文。保留人名和语气，禁止复述原文、解释或回答对白里的问题。"
)


def ensure_model():
    required = ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")
    if all((ASR_DIR / name).is_file() for name in required):
        return
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    archive = MODEL_DIR / "nemotron-ja-streaming-int8.zip"
    if not archive.exists():
        print("首次启动，下载约 438 MiB 的日语流式识别模型…")
        partial = archive.with_suffix(".zip.part")
        urllib.request.urlretrieve(ASR_URL, partial)
        partial.replace(archive)
    with zipfile.ZipFile(archive) as bundle:
        for name in required:
            matches = [item for item in bundle.namelist() if item.endswith("/" + name) or item == name]
            if not matches:
                raise RuntimeError(f"模型压缩包缺少文件：{name}")
            target = ASR_DIR / name
            target.parent.mkdir(parents=True, exist_ok=True)
            partial = target.with_suffix(target.suffix + ".part")
            with bundle.open(matches[0]) as source, partial.open("wb") as output:
                shutil.copyfileobj(source, output)
            partial.replace(target)
    archive.unlink(missing_ok=True)


def create_recognizer(max_segment_seconds=20):
    return sherpa_onnx.OnlineRecognizer.from_transducer(
        tokens=str(ASR_DIR / "tokens.txt"),
        encoder=str(ASR_DIR / "encoder.int8.onnx"),
        decoder=str(ASR_DIR / "decoder.int8.onnx"),
        joiner=str(ASR_DIR / "joiner.int8.onnx"),
        num_threads=max(1, min(4, os.cpu_count() or 1)),
        decoding_method="greedy_search",
        provider="cpu",
        enable_endpoint_detection=True,
        rule1_min_trailing_silence=1.2,
        rule2_min_trailing_silence=0.5,
        rule3_min_utterance_length=max_segment_seconds,
    )


def create_japanese_stream(recognizer):
    stream = recognizer.create_stream()
    stream.set_option("language", "ja")
    return stream


class OllamaTranslator:
    def __init__(self):
        self.client = httpx.AsyncClient(timeout=None, trust_env=False)

    async def stream(self, source, emit=None):
        body = {
            "model": MODEL,
            "stream": True,
            "keep_alive": "30m",
            "options": {"temperature": 0, "num_ctx": 2048, "num_predict": 128},
            "messages": [
                {"role": "system", "content": PROMPT},
                {"role": "user", "content": f"将这句日语译成简体中文\n{source}"},
            ],
        }
        result = ""
        done = False
        async with self.client.stream("POST", "http://127.0.0.1:11434/api/chat", json=body, timeout=90) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line:
                    continue
                event = json.loads(line)
                if event.get("error"):
                    raise RuntimeError(event["error"])
                done = done or event.get("done", False)
                if event.get("done_reason") == "length":
                    raise RuntimeError("本地译文被输出长度上限截断")
                delta = event.get("message", {}).get("content", "")
                if delta:
                    result += delta
                    if emit is not None:
                        await emit(result)
        if not done or not result.strip():
            raise RuntimeError("Ollama 没有返回完整译文")
        return result

    async def close(self):
        await self.client.aclose()


async def handle(ws):
    if ws.request.path == "/ahead":
        await handle_ahead(ws, asr, create_japanese_stream, OllamaTranslator)
        return
    if ws.request.path != "/":
        await ws.close(1008)
        return

    recognizer = asr
    stream = create_japanese_stream(recognizer)
    translator = OllamaTranslator()
    generation = 0
    utterance_id = 1
    current_text = ""
    last_translation_key = None
    translation_revisions = 0
    decoded_seconds = 0.0
    decode_compute_seconds = 0.0
    next_report_seconds = 5.0
    latest_hypothesis = asyncio.Queue(1)
    audio_queue = asyncio.Queue(8)

    async def send(event):
        await ws.send(json.dumps({"generation": generation, **event}, ensure_ascii=False))

    async def translation_loop():
        nonlocal last_translation_key
        while True:
            epoch, item_id, text, final = await latest_hypothesis.get()
            while True:
                if not final:
                    await asyncio.sleep(0.18)
                    while not latest_hypothesis.empty():
                        newer = latest_hypothesis.get_nowait()
                        if newer[0] == generation:
                            epoch, item_id, text, final = newer
                if epoch == generation and is_new_translation(last_translation_key, epoch, item_id, text):
                    break
                if not latest_hypothesis.empty():
                    epoch, item_id, text, final = latest_hypothesis.get_nowait()
                    continue
                epoch, item_id, text, final = await latest_hypothesis.get()
            last_translation_key = (epoch, item_id, text)
            started = time.monotonic()
            first_token_at = None
            revisions_at_start = translation_revisions
            try:
                async def emit(zh):
                    nonlocal first_token_at
                    if epoch == generation:
                        if first_token_at is None:
                            first_token_at = time.monotonic()
                        await send({"type": "translation", "id": item_id, "text": zh})
                await translator.stream(text, emit)
                ttft = first_token_at - started if first_token_at is not None else None
                timing = f"TTFT={ttft:.2f}s" if ttft is not None else "TTFT=timeout"
                print(
                    f"Translation source={len(text)} chars {timing} "
                    f"total={time.monotonic() - started:.2f}s "
                    f"coalesced={translation_revisions - revisions_at_start}"
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                print("Translation:", exc)
                await send({"type": "status", "error": True, "text": "翻译失败，请检查 Ollama"})

    def decode_frame(active_stream, frame):
        samples = np.frombuffer(frame, dtype="<i2").astype(np.float32) / 32768
        active_stream.accept_waveform(16000, samples)
        while recognizer.is_ready(active_stream):
            recognizer.decode_stream(active_stream)
        return recognizer.get_result(active_stream).strip(), recognizer.is_endpoint(active_stream)

    async def decode_audio():
        nonlocal generation, stream, current_text, utterance_id, translation_revisions
        nonlocal decoded_seconds, decode_compute_seconds, next_report_seconds
        previous_hypothesis = ""
        stable_hypothesis = ""
        last_enqueued_hypothesis = ""
        while True:
            epoch, frame = await audio_queue.get()
            if epoch != generation:
                continue
            if isinstance(frame, str) and frame == "reset":
                recognizer.reset(stream)
                current_text = ""
                previous_hypothesis = ""
                stable_hypothesis = ""
                last_enqueued_hypothesis = ""
                utterance_id = 1
                continue
            if frame is None:
                if current_text:
                    await send({"type": "final", "id": utterance_id, "text": current_text})
                    if latest_hypothesis.full():
                        latest_hypothesis.get_nowait()
                    latest_hypothesis.put_nowait((epoch, utterance_id, current_text, True))
                recognizer.reset(stream)
                current_text = ""
                previous_hypothesis = ""
                stable_hypothesis = ""
                last_enqueued_hypothesis = ""
                utterance_id += 1
                continue
            started = time.monotonic()
            result, endpoint = await asyncio.to_thread(decode_frame, stream, frame)
            decoded_seconds += len(frame) / 32000
            decode_compute_seconds += time.monotonic() - started
            if decoded_seconds >= next_report_seconds:
                print(
                    f"ASR audio={decoded_seconds:.1f}s "
                    f"compute={decode_compute_seconds:.2f}s "
                    f"RTF={decode_compute_seconds/decoded_seconds:.2f} "
                    f"queue={audio_queue.qsize()}"
                )
                next_report_seconds += 5.0
            if epoch != generation:
                continue
            if result and result != current_text:
                current_text = result
                await send({"type": "draft", "id": utterance_id, "text": result})
                stable_hypothesis = common_prefix(previous_hypothesis, result)
                previous_hypothesis = result
                if should_enqueue_prefix(last_enqueued_hypothesis, stable_hypothesis):
                    last_enqueued_hypothesis = stable_hypothesis
                    item = (epoch, utterance_id, stable_hypothesis, endpoint)
                    if latest_hypothesis.full():
                        latest_hypothesis.get_nowait()
                        translation_revisions += 1
                    latest_hypothesis.put_nowait(item)
            if endpoint:
                result = result or current_text
                if result:
                    await send({"type": "final", "id": utterance_id, "text": result})
                    if latest_hypothesis.full():
                        latest_hypothesis.get_nowait()
                    latest_hypothesis.put_nowait((epoch, utterance_id, result, True))
                recognizer.reset(stream)
                current_text = ""
                previous_hypothesis = ""
                stable_hypothesis = ""
                last_enqueued_hypothesis = ""
                utterance_id += 1

    translator_task = asyncio.create_task(translation_loop())
    decoder_task = asyncio.create_task(decode_audio())
    try:
        await ws.send(json.dumps({"type": "ready"}))
        async for message in ws:
            if not isinstance(message, bytes):
                control = json.loads(message)
                if control.get("type") == "reset":
                    generation = int(control["generation"])
                    while not audio_queue.empty():
                        audio_queue.get_nowait()
                    while not latest_hypothesis.empty():
                        latest_hypothesis.get_nowait()
                    await audio_queue.put((generation, "reset"))
                    decoded_seconds = 0.0
                    decode_compute_seconds = 0.0
                    next_report_seconds = 5.0
                elif control.get("type") == "flush":
                    await audio_queue.put((generation, None))
                continue
            if len(message) != FRAME_BYTES:
                await ws.close(1003, "expected 64 ms mono PCM16 frames")
                break
            if audio_queue.full():
                await send({"type": "status", "error": True, "text": "识别落后于播放，请暂停等待追赶"})
            await audio_queue.put((generation, message))
    finally:
        decoder_task.cancel()
        translator_task.cancel()
        await asyncio.gather(decoder_task, translator_task, return_exceptions=True)
        await translator.close()


async def main():
    global asr
    ensure_model()
    print("加载日语在线流式识别模型…")
    asr = create_recognizer(max_segment_seconds=6)
    print("连接本地 Qwen 翻译模型…")
    async with httpx.AsyncClient(trust_env=False, timeout=90) as client:
        response = await client.post(
            "http://127.0.0.1:11434/api/chat",
            json={"model": MODEL, "stream": False, "messages": [
                {"role": "user", "content": "こんにちは。请翻译为简体中文。"}
            ]},
        )
        response.raise_for_status()
    async with serve(
        handle, "127.0.0.1", PORT,
        origins=[re.compile(r"chrome-extension://[a-p]{32}")],
        max_size=4096, compression=None,
    ):
        print("日语流式字幕已就绪。关闭窗口可停止服务。")
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
