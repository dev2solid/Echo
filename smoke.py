"""Exercise the running server without opening a real microphone."""
import asyncio
import json
import os
from urllib.request import urlopen

import numpy as np
from dotenv import load_dotenv
from websockets.asyncio.client import connect

from engine import ROOT, speaker

load_dotenv(ROOT / ".env")
HOST = "127.0.0.1:" + os.getenv("PORT", "7860")


def recording(tts, text):
    audio = tts.generate(text)
    samples = np.array(audio.samples)
    resampled = np.interp(np.arange(0, len(samples), audio.sample_rate / 16000),
                          np.arange(len(samples)), samples)
    return (np.clip(resampled, -1, 1) * 32767).astype("<i2").tobytes() + bytes(48000)


async def send(ws, data):
    for i in range(0, len(data), 1280):
        await ws.send(data[i:i+1280].ljust(1280, b"\0"))
        await asyncio.sleep(.04)


async def test():
    origin = "http://" + HOST
    for path in ("/", "/static/app.js", "/static/mic.js", "/static/style.css"):
        with urlopen(origin + path, timeout=5) as response:
            assert response.status == 200 and response.read()
    print("Page and assets OK", flush=True)
    tts = speaker()
    first = recording(tts, "Tell me a story about a small dog.")
    second = recording(tts, "What is two plus two?")
    async with connect("ws://" + HOST + "/voice", origin=origin, proxy=None) as ws:
        assert json.loads(await ws.recv())["type"] == "ready"
        await send(ws, first)
        turns = finals = 0
        audio = partial = False
        answer = ""
        while True:
            message = await asyncio.wait_for(ws.recv(), 30)
            if isinstance(message, bytes):
                assert np.any(np.frombuffer(message, dtype="<i2"))
                if turns == 1 and not audio:
                    audio = True
                    await send(ws, second)
                elif turns == 2:
                    assert finals == 2 and answer
                    audio = True
                continue
            event = json.loads(message)
            kind = event["type"]
            if kind == "interrupt":
                turns += 1
                answer, audio = "", False
            elif kind == "partial":
                partial = True
            elif kind == "final":
                finals += 1
                print("User:", event["text"], flush=True)
            elif kind == "token":
                answer += event["text"]
            elif kind == "error":
                raise RuntimeError(event)
            elif kind == "done" and turns == 2:
                assert partial and audio and finals == 2
                print("Echo:", answer)
                print("Two turns and speech playback data OK")
                return


if __name__ == "__main__":
    asyncio.run(test())
