"""Local Pipecat processors. A turn number invalidates queued work on barge-in."""
import asyncio
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import sherpa_onnx as sherpa
from pipecat.frames.frames import DataFrame, InputAudioRawFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker
from pipecat.processors.frame_processor import FrameProcessor

ROOT = Path(__file__).resolve().parent
MODELS = ROOT / "models"
ASR = MODELS / "sherpa-onnx-streaming-zipformer-en-2023-06-26"
VOICE = MODELS / "vits-piper-en_US-lessac-medium"


def recognizer():
    files = {name: str(next(ASR.glob(f"{name}-*.int8.onnx")))
             for name in ("encoder", "decoder", "joiner")}
    return sherpa.OnlineRecognizer.from_transducer(
        **files, tokens=str(ASR / "tokens.txt"), enable_endpoint_detection=True,
        rule2_min_trailing_silence=0.58, rule3_min_utterance_length=35,
    )


def speaker():
    vits = sherpa.OfflineTtsVitsModelConfig(
        model=str(VOICE / "en_US-lessac-medium.onnx"),
        tokens=str(VOICE / "tokens.txt"), data_dir=str(VOICE / "espeak-ng-data"),
    )
    model = sherpa.OfflineTtsModelConfig(vits=vits, num_threads=3)
    return sherpa.OfflineTts(sherpa.OfflineTtsConfig(model=model))


class Brain:
    """MLX uses thread-local streams. Load and iterate on one dedicated thread."""
    def __init__(self):
        from mlx_lm import load, stream_generate
        self.model, self.tokenizer = load(str(MODELS / "qwen"))
        self.stream = stream_generate

    def tokens(self, messages):
        prompt = self.tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
        for part in self.stream(self.model, self.tokenizer, prompt=prompt, max_tokens=96):
            if part.text:
                yield part.text


class Models:
    def __init__(self):
        if not all(path.exists() for path in (ASR, VOICE, MODELS / "qwen/model.safetensors")):
            raise RuntimeError("Missing models. Run python download.py first.")
        self.asr = recognizer()
        self.tts = speaker()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.brain = self.pool.submit(Brain).result()


@dataclass
class Utterance(DataFrame):
    turn: int
    text: str


@dataclass
class Phrase(DataFrame):
    turn: int
    text: str  # Empty marks the end of synthesis.


class Session:
    def __init__(self, models, socket):
        self.models = models
        self.socket = socket
        self.turn = 0
        self.history = []
        self.system = (ROOT / "prompt.txt").read_text().strip()

    async def event(self, kind, text=""):
        await self.socket.send_json({"type": kind, "text": text})

    def worker(self):
        return PipelineWorker(
            Pipeline([SpeechToText(self), LanguageModel(self), TextToSpeech(self)]),
            enable_rtvi=False, enable_turn_tracking=False, idle_timeout_secs=None,
        )


class Stage(FrameProcessor):
    accepts = None

    def __init__(self, session):
        super().__init__()
        self.session = session

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if not isinstance(frame, self.accepts):
            await self.push_frame(frame, direction)
            return
        try:
            await self.handle(frame)
        except Exception:
            await self.session.event("error", f"{type(self).__name__} failed. Check the server terminal.")
            raise


class SpeechToText(Stage):
    accepts = InputAudioRawFrame

    def __init__(self, session):
        super().__init__(session)
        self.asr = session.models.asr
        self.stream = self.asr.create_stream()
        self.partial = ""

    def decode(self, audio):
        samples = np.frombuffer(audio, dtype="<i2").astype(np.float32) / 32768
        self.stream.accept_waveform(16000, samples)
        while self.asr.is_ready(self.stream):
            self.asr.decode_stream(self.stream)
        text = self.asr.get_result(self.stream).strip().lower()
        end = self.asr.is_endpoint(self.stream)
        if end:
            self.asr.reset(self.stream)
        return text, end

    async def handle(self, frame):
        s = self.session
        text, end = await asyncio.to_thread(self.decode, frame.audio)
        if text and not self.partial:
            s.turn += 1
            await s.event("interrupt")
        if text and text != self.partial:
            self.partial = text
            await s.event("partial", text)
        if end and self.partial:
            await s.event("final", self.partial)
            await self.push_frame(Utterance(s.turn, self.partial))
            self.partial = ""


def spoken_math(text):
    """Resolve common homophones only next to spoken arithmetic operators."""
    operator = r"(?:plus|minus|times|divided by|multiplied by)"
    number = r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|too|to|won|for|ate|\d+)"
    values = {"too": "two", "to": "two", "won": "one", "for": "four", "ate": "eight"}

    def replace(match):
        left, op, right = match.groups()
        return f"{values.get(left, left)} {op} {values.get(right, right)}"

    return re.sub(rf"\b({number}) ({operator}) ({number})\b", replace, text)


class LanguageModel(Stage):
    accepts = Utterance

    async def handle(self, frame):
        s = self.session
        messages = [{"role": "system", "content": s.system}, *s.history[-12:],
                    {"role": "user", "content": spoken_math(frame.text)}]
        tokens = s.models.brain.tokens(messages)
        answer = pending = ""
        loop = asyncio.get_running_loop()
        while frame.turn == s.turn:
            token = await loop.run_in_executor(s.models.pool, next, tokens, None)
            if frame.turn != s.turn:
                return
            if token is None:
                if not answer.strip():
                    await s.event("error", "Empty model response. Please restart the session.")
                    return
                if pending.strip():
                    await self.push_frame(Phrase(frame.turn, pending.strip()))
                s.history = messages[1:] + [{"role": "assistant", "content": answer}]
                await self.push_frame(Phrase(frame.turn, ""))
                return
            answer += token
            pending += token
            await s.event("token", token)
            if re.search(r"[.!?]\s*$", pending) or (len(pending) > 68 and token.startswith(" ")):
                await self.push_frame(Phrase(frame.turn, pending.strip()))
                pending = ""
                if len(re.findall(r"[.!?](?:\s|$)", answer)) >= 2:
                    s.history = messages[1:] + [{"role": "assistant", "content": answer}]
                    await self.push_frame(Phrase(frame.turn, ""))
                    return


class TextToSpeech(Stage):
    accepts = Phrase

    async def handle(self, frame):
        s = self.session
        if frame.turn != s.turn:
            return
        if not frame.text:
            await s.event("done")
            return
        audio = await asyncio.to_thread(s.models.tts.generate, frame.text)
        pcm = (np.clip(audio.samples, -1, 1) * 32767).astype("<i2").tobytes()
        if not pcm:
            raise ValueError("No audio from Piper")
        for offset in range(0, len(pcm), 4410):
            if frame.turn != s.turn:
                return
            await s.socket.send_bytes(pcm[offset:offset+4410])
            await asyncio.sleep(0)
