# Echo

**An interruptible voice assistant that runs entirely on your Mac.**

Open a browser tab, ask a question, and hear a spoken reply. Speak again mid-answer and Echo stops playback to listen. Both sides of the conversation appear in a live transcript you can copy or clear.

**Python 3.12 · Pipecat · FastAPI · MLX · Web Audio**

![Echo’s browser interface with a blue audio visualization, Start and Stop controls, and a live transcript panel](preview.png)

## Why Echo?

Voice assistants need to do two things at once. They have to speak naturally and keep listening for the moment you want to jump in. Echo explores how to handle that overlap on a single laptop, with no hosted inference, API keys, or per-minute fees.

The browser captures and plays audio. A local Python server runs three models through custom [Pipecat](https://github.com/pipecat-ai/pipecat) processors. After the initial downloads, the conversation works offline.

## How a conversation works

| Stage | Implementation | What happens |
| --- | --- | --- |
| Capture | [AudioWorklet](web/mic.js) + WebSocket | The browser sends 40 ms chunks of 16 kHz mono audio to the local server. |
| Recognition | [Zipformer](https://k2-fsa.github.io/sherpa/onnx/pretrained_models/online-transducer/zipformer-transducer-models.html) | Partial words appear as you speak. A pause marks the end of your turn. |
| Response | [Qwen2.5 1.5B Instruct](https://huggingface.co/mlx-community/Qwen2.5-1.5B-Instruct-4bit) + MLX | A dedicated thread streams tokens using the system prompt and up to six previous exchanges. |
| Synthesis | [Piper Lessac](https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models) + sherpa-onnx | Short phrases become speech while the language model continues generating. |
| Playback | [Web Audio](web/app.js) | The browser queues audio chunks in order and updates the listening, thinking, and speaking indicators. |

### Handling interruptions

Stopping the speaker is only half the problem. Audio from the previous answer can still be waiting in the synthesis queue. When the recognizer detects the first words of a new turn, [the pipeline](engine.py) increments a turn number and tells the browser to clear its scheduled audio. Each downstream processor checks that number before sending more output. Late results from the old turn are discarded.

The transcript shows text as it is generated, so you may see words that Echo never finished saying.

## Quick start

Use an **Apple Silicon Mac**, native ARM64 Python 3.12, Chrome, and about 5 GB of free disk space. The first installation downloads Python packages and roughly 1.25 GB of model files. The [downloader](download.py) checks each file against a [SHA-256 manifest](checksums.txt).

```sh
git clone https://github.com/dev2solid/Echo.git
cd Echo
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
python download.py
python server.py
```

Open **[http://127.0.0.1:7860/](http://127.0.0.1:7860/)** when the server is ready. Press **Start** and allow microphone access.

**Try an interruption.** Ask Echo to tell you a story. While it speaks, ask “What is the capital of France?” The story should stop and the new question should appear in the transcript.

Press **Stop** to release the microphone and end the session. Copy or clear the transcript before reloading the page. Press Control-C in Terminal to shut down the server.

For subsequent runs, open Terminal in the Echo directory and run

```sh
source .venv/bin/activate
python server.py
```

## Configuration and privacy

- **Personality** — Edit [prompt.txt](prompt.txt) and start a new session. The pipeline limits answers to two sentences or 96 tokens.
- **Port** — Change `PORT` in `.env` and restart the server. No credentials are required.
- **Local data** — Audio and conversation context stay on the device. Echo does not write recordings or transcripts to disk. The visible transcript stays in the tab until cleared or reloaded.
- **Network boundary** — The [server](server.py) binds to loopback and supports one active conversation. It has no authentication and is intended for local use.

## Verification

With Echo running and no browser session active, open a second Terminal in the project directory and run

```sh
source .venv/bin/activate
python smoke.py
```

The [smoke test](smoke.py) loads the page and browser assets, sends two synthesized utterances through the WebSocket, and checks for partial transcripts, completed turns, generated text, and non-silent audio. It runs without a physical microphone. Use the interruption exercise above to check playback on your own hardware.

## Limitations and troubleshooting

Echo is tuned for short English conversations. It has no live web access. The small language model can make mistakes, and speech recognition may mishear names or homophones. Long turns split after about 35 seconds. Interruption takes effect once the recognizer detects words.

| Symptom | What to try |
| --- | --- |
| Microphone blocked | Allow access in Chrome site settings and macOS System Settings → Privacy & Security → Microphone. Reload the local URL. |
| Echo hears its own replies | Use headphones or lower the speaker volume. |
| Model download interrupted | Run `python download.py` again. Verified files are reused. Investigate repeated checksum mismatches before proceeding. |
| Server fails to start | Check `python -V`, `uname -m`, and `python -m pip check`. Use the versions in [requirements.txt](requirements.txt). |

## Credits

Echo builds on the [Pipecat quickstart](https://docs.pipecat.ai/pipecat/get-started/quickstart), [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx), and [MLX LM](https://github.com/ml-explore/mlx-lm). Model weights are downloaded separately. Consult the upstream model terms and the Lessac voice's included `MODEL_CARD` before redistribution.
