import asyncio
import os
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["LOGURU_LEVEL"] = "WARNING"

from pipecat.frames.frames import InputAudioRawFrame
from pipecat.workers.runner import WorkerRunner
from engine import Models, Session

PORT = int(os.getenv("PORT", "7860"))


@asynccontextmanager
async def lifespan(app):
    app.state.models = Models()
    app.state.busy = asyncio.Lock()
    yield
    app.state.models.pool.shutdown()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=ROOT / "web"))


@app.get("/")
async def index():
    return FileResponse(ROOT / "web/index.html")


@app.websocket("/voice")
async def voice(ws: WebSocket):
    if ws.headers.get("origin") not in {f"http://{host}:{PORT}" for host in ("127.0.0.1", "localhost")}:
        return await ws.close(code=1008)
    await ws.accept()
    if app.state.busy.locked():
        await ws.send_json({"type": "error", "text": "Echo is in use. Stop the other session first."})
        return await ws.close()
    async with app.state.busy:
        session = Session(app.state.models, ws)
        worker = session.worker()
        runner = WorkerRunner(handle_sigint=False)
        await runner.add_workers(worker)
        running = asyncio.create_task(runner.run())
        try:
            await ws.send_json({"type": "ready", "rate": session.models.tts.sample_rate})
            while not running.done():
                data = await ws.receive_bytes()
                if len(data) != 1280:
                    await session.event("error", "Expected 40 ms of mono PCM audio.")
                    break
                await worker.queue_frame(InputAudioRawFrame(data, 16000, 1))
        except WebSocketDisconnect:
            pass
        finally:
            session.turn += 1
            await worker.cancel()
            with suppress(asyncio.CancelledError):
                await running


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT, ws_max_size=4096)
