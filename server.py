# /// script
# requires-python = ">=3.11,<3.13"
# dependencies = ["faster-whisper==1.1.1", "websockets==14.2", "requests>=2.32,<3"]
# ///
"""Japanese tab audio to Chinese captions on localhost."""
import asyncio
import json
import os
import re
import time
import urllib.request
import urllib.error
from pathlib import Path

PORT = 18765
MODEL = "qwen2.5:3b"
CACHE = Path(__file__).resolve().parent / "models"
FRAME = 2048  # 64 ms, 16 kHz mono signed PCM16
http = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def translate(text, context=""):
    prompt = "把最后一条日语对白翻译成自然简洁的简体中文。保留人名，只输出这条译文，不解释，不复述原文。"
    data = dict(model=MODEL, stream=False, keep_alive="30m",
                options=dict(temperature=0, num_ctx=2048, num_predict=128),
                messages=[dict(role="system", content=prompt),
                          dict(role="user", content=f"上文：{context}\n本条：{text}")])
    req = urllib.request.Request("http://127.0.0.1:11434/api/chat",
                                 json.dumps(data).encode(), {"Content-Type": "application/json"})
    with http.open(req, timeout=90) as response:
        result = json.load(response)["message"]["content"].strip()
    if not result:
        raise ValueError("翻译为空")
    return result


class Segment:
    def __init__(self):
        self.buf = bytearray()
        self.silent = 0

    def feed(self, frame):
        samples = memoryview(frame).cast("h")
        loud = sum(x*x for x in samples) > len(samples)*100**2
        if not loud and not self.buf:
            return
        self.buf.extend(frame)
        self.silent = 0 if loud else self.silent + 1
        if self.silent >= 6 or len(self.buf) >= 72*FRAME:
            return self.take()

    def take(self):
        audio = bytes(self.buf)
        self.buf.clear()
        self.silent = 0
        return audio


def recognize(audio):
    import numpy as np
    samples = np.frombuffer(audio, dtype="<i2").astype("float32") / 32768
    segments, _ = asr.transcribe(samples, language="ja", beam_size=1, temperature=0,
                                 condition_on_previous_text=False, vad_filter=True,
                                 vad_parameters=dict(min_silence_duration_ms=350))
    return "".join(seg.text for seg in segments).strip()


async def handle(ws):
    if ws.request.path != "/":
        await ws.close(1008)
        return
    generation = 0
    segment = Segment()
    pending = asyncio.Queue(8)
    recognized = asyncio.Queue(8)

    async def report(epoch, message):
        await ws.send(json.dumps(dict(type="status", text=message, error=True,
                                      transient=True, generation=epoch)))

    async def transcribe():
        while True:
            epoch, audio = await pending.get()
            if epoch != generation:
                continue
            try:
                start = time.monotonic()
                text = await asyncio.to_thread(recognize, audio)
                if text and epoch == generation:
                    await recognized.put((epoch, text, time.monotonic()-start))
            except Exception as exc:
                print("ASR:", exc)
                await report(epoch, "日语识别失败，请检查服务窗口")

    async def render():
        context = ""
        last_epoch = None
        index = 0
        while True:
            epoch, text, asr_seconds = await recognized.get()
            if epoch != generation:
                continue
            if epoch != last_epoch:
                context = ""
                last_epoch = epoch
            try:
                start = time.monotonic()
                zh = await asyncio.to_thread(translate, text, context)
                if epoch != generation:
                    continue
                context = text[-120:]
                index += 1
                await ws.send(json.dumps(dict(type="translation", generation=epoch, id=index, text=zh)))
                print(f"#{index} ASR {asr_seconds:.2f}s MT {time.monotonic()-start:.2f}s backlog {pending.qsize()}/{recognized.qsize()}")
            except Exception as exc:
                print("MT:", exc)
                await report(epoch, "翻译失败，请检查 Ollama")

    tasks = [asyncio.create_task(transcribe()), asyncio.create_task(render())]
    try:
        await ws.send('{"type":"ready"}')
        async for message in ws:
            if isinstance(message, bytes):
                if len(message) != FRAME:
                    await ws.close(1003)
                    break
                audio = segment.feed(message)
            else:
                control = json.loads(message)
                if control["type"] == "reset":
                    generation = int(control["generation"])
                    segment = Segment()
                    for queue in (pending, recognized):
                        while not queue.empty():
                            queue.get_nowait()
                    continue
                audio = segment.take()
            if audio:
                if pending.full():
                    await report(generation, "识别积压，建议暂停播放等待处理")
                await pending.put((generation, audio))
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def main():
    global asr
    from faster_whisper import WhisperModel
    from websockets.asyncio.server import serve
    print("检查本地翻译模型…")
    try:
        print("测试翻译：", translate("こんにちは。"))
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(
            "无法连接 Ollama。请安装 Ollama、启动它，并运行 "
            "'ollama pull qwen2.5:3b' 后重试。"
        ) from exc
    device = os.getenv("ASR_DEVICE", "cpu")
    path = os.getenv("ASR_MODEL", "small")
    print("载入 Whisper", path, device)
    asr = WhisperModel(path, device=device, compute_type="int8", cpu_threads=4,
                       download_root=str(CACHE))
    async with serve(handle, "127.0.0.1", PORT, origins=[re.compile(r"chrome-extension://[a-p]{32}")],
                     max_size=4096, compression=None):
        print("已就绪，可在视频页点击扩展图标。关闭此窗口可停止服务。")
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
