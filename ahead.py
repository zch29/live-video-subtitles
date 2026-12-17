"""Read a public YouTube Japanese audio track ahead of a VOD player's clock."""
import asyncio
import json
import math
import os
import re
import shutil
import time
from urllib.parse import urlsplit

import numpy as np

RATE = 16000
LOOKAHEAD = 25


class AheadError(Exception):
    pass


class AudioReadError(AheadError):
    pass


async def terminate(process):
    if process.returncode is None:
        try:
            process.kill()
        except ProcessLookupError:
            pass
    # Drain the pipe so a paused ffmpeg writer cannot block shutdown.
    await process.communicate()


async def resolve_track(video_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise AheadError("视频编号无效")
    if not shutil.which("yt-dlp") or not shutil.which("ffmpeg"):
        raise AheadError("预读需要 yt-dlp 和 FFmpeg，请按 README 安装")
    process = await asyncio.create_subprocess_exec(
        "yt-dlp", "--ignore-config", "--no-playlist", "--no-warnings",
        "--socket-timeout", "8", "--retries", "1", "--get-url",
        "-f", "bestaudio[language^=ja][protocol=https][ext=m4a]/bestaudio[language^=ja][protocol=https]",
        "https://www.youtube.com/watch?v=" + video_id,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout=35)
    finally:
        if process.returncode is None:
            await terminate(process)
    url = output.decode().strip()
    if process.returncode or not url or "\n" in url:
        raise AheadError("没有可用的公开日语音轨，或 YouTube 解析失败")
    target = urlsplit(url)
    if target.scheme != "https" or not (target.hostname or "").endswith(".googlevideo.com"):
        raise AheadError("音轨来源不支持预读")
    return url


async def read_pcm(url, offset, seconds):
    # Preserve the same HTTPS proxy used by yt-dlp, including on builds that read
    # only the lowercase variables.
    env = os.environ.copy()
    if proxy := env.get("https_proxy") or env.get("HTTPS_PROXY"):
        env["http_proxy"] = env["https_proxy"] = proxy
    process = await asyncio.create_subprocess_exec(
        "ffmpeg", "-nostdin", "-loglevel", "error", "-rw_timeout", "12000000",
        "-ss", str(offset), "-i", url, "-t", str(seconds), "-vn", "-ac", "1", "-ar", str(RATE),
        "-f", "s16le", "pipe:1", stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, env=env,
    )
    try:
        while True:
            try:
                frame = await asyncio.wait_for(process.stdout.readexactly(2 * 1024), 18)
            except asyncio.IncompleteReadError as exc:
                if exc.partial:
                    yield exc.partial
                break
            yield frame
        _, stderr = await process.communicate()
        if process.returncode:
            # Only expose HTTP status, never a signed media URL.
            status = re.search(rb"(?:HTTP error |Server returned )(\d{3})", stderr)
            code = f"（HTTP {status[1].decode()}）" if status else ""
            raise AudioReadError(f"音轨读取失败{code}，请检查网络或换一个有公开日语音轨的视频")
    finally:
        await terminate(process)


def decode(recognizer, stream, frame):
    samples = np.frombuffer(frame, dtype="<i2").astype(np.float32) / 32768
    stream.accept_waveform(RATE, samples)
    while recognizer.is_ready(stream):
        recognizer.decode_stream(stream)
    if recognizer.is_endpoint(stream):
        result = recognizer.get_result_all(stream)
        recognizer.reset(stream)
        return result


def flush(recognizer, stream):
    stream.accept_waveform(RATE, np.zeros(RATE, dtype=np.float32))
    stream.input_finished()
    while recognizer.is_ready(stream):
        recognizer.decode_stream(stream)
    return recognizer.get_result_all(stream)


def timing(result, offset, until):
    stamps = result.timestamps
    start = offset + result.start_time + (stamps[0] if stamps else 0)
    end = offset + result.start_time + stamps[-1] + 0.45 if stamps else until
    return round(start, 3), round(min(until, max(start + 0.6, end)), 3)


async def prepare(recognizer, stream, translator, frames, offset, duration, position, send):
    started = time.monotonic()
    segments = asyncio.Queue(maxsize=2)

    async def recognize():
        cursor = offset
        async for frame in frames:
            while cursor - position() >= LOOKAHEAD:
                await asyncio.sleep(0.15)
            cursor += len(frame) / (2 * RATE)
            result = await asyncio.to_thread(decode, recognizer, stream, frame)
            if result is not None:
                # Only publish coverage through a completed ASR boundary.
                boundary = min(cursor, duration, offset + recognizer.start_time(stream))
                await segments.put((result, boundary))
        if cursor <= offset or cursor < duration - 1.25:
            raise AheadError("音轨提前中断，未覆盖剩余视频")
        tail = await asyncio.to_thread(flush, recognizer, stream)
        await segments.put((tail, duration))
        await segments.put(None)

    async def translate():
        until = offset

        while item := await segments.get():
            result, until = item
            text = result.text.strip()
            if text:
                start, end = timing(result, offset, until)
                if end > start:
                    zh = (await translator.stream(text)).strip()
                    if not zh:
                        raise AheadError("本地模型没有返回译文")
                    await send("cue", start=start, end=end, text=zh)
            await send("buffer", until=until)
            print(f"预读到 {until:.2f}s，领先 {until - position():.2f}s，耗时 {time.monotonic()-started:.2f}s")
        await send("complete", until=until)

    tasks = [asyncio.create_task(recognize()), asyncio.create_task(translate())]
    try:
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def handle_ahead(ws, recognizer, create_stream, translator_factory):
    translator = translator_factory()
    job = None
    track = None
    source_id = None
    position = 0.0
    generation = -1

    async def run(video_id, epoch, start, duration):
        nonlocal track, source_id

        async def send(kind, **data):
            await ws.send(json.dumps(dict(type=kind, generation=epoch, **data), ensure_ascii=False))

        try:
            offset = max(0, start - 1)
            for attempt in range(2):
                if source_id != video_id or track is None:
                    track = await resolve_track(video_id)
                    source_id = video_id
                frames = read_pcm(track, offset, duration - offset)
                try:
                    first = await anext(frames, None)
                except (AudioReadError, TimeoutError):
                    track = None
                    if attempt == 0:
                        continue
                    raise
                if first is None:
                    raise AheadError("音轨没有返回音频")
                async def replay_first():
                    yield first
                    async for frame in frames:
                        yield frame
                try:
                    await prepare(recognizer, create_stream(recognizer), translator, replay_first(),
                                  offset, duration, lambda: position, send)
                    break
                finally:
                    await frames.aclose()
        except AheadError as exc:
            await send("failed", text=str(exc))
        except (TimeoutError, OSError):
            await send("failed", text="预读超时，请检查网络或本机翻译服务")
        except Exception as exc:
            print("预读失败", type(exc).__name__)
            await send("failed", text="日语预读失败，请检查识别和翻译服务")

    async def cancel():
        if job is not None:
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)

    try:
        await ws.send(json.dumps({"type": "ready"}))
        async for message in ws:
            data = json.loads(message)
            pos = float(data["position"])
            if not math.isfinite(pos) or pos < 0:
                break
            if data["type"] == "start":
                await cancel()
                duration = float(data["duration"])
                if not math.isfinite(duration) or not pos < duration:
                    break
                position = pos
                generation = int(data["generation"])
                job = asyncio.create_task(run(data["videoId"], generation, pos, duration))
            elif data["type"] == "position" and data["generation"] == generation:
                position = pos
    finally:
        await cancel()
        await translator.close()
