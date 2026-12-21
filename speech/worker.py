"""
TwoHobby call translator: runs on our own Mac and connects to the site.

    speech/.venv/bin/python speech/worker.py

Settings come from speech/worker.env (not in git):

    TWOHOBBY_INTERPRETER_URL=wss://<site>/ws/interpreter/
    TWOHOBBY_INTERPRETER_TOKEN=<the same value as INTERPRETER_TOKEN on Heroku>

During a call between people who chose different languages, the site
sends each person's microphone audio. This program cuts it into phrases
(a pause ends a phrase), then for each phrase: speech -> text ->
translation -> speech, and sends the result back. Nothing is saved.

The models (about 8 GB of memory) are not kept loaded. When someone
presses Call, the site sends "wake" and the models load in a separate
process while the phone rings (about 15 seconds). Speech that arrives
before they are ready waits and is translated as soon as they are.
A few quiet minutes after the call, the process ends and the memory is
freed. speech/install_translator.sh starts this program at login.
"""

import asyncio
import base64
import concurrent.futures
import io
import json
import logging
import multiprocessing
import os
import struct
import sys
import threading
import time
import wave

import numpy as np
import websockets

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Only light helpers here: the models load in the engine process.
from engine import SAMPLE_RATE, resample  # noqa: E402

log = logging.getLogger("translator")

HERE = os.path.dirname(os.path.abspath(__file__))

# A phrase ends after this much quiet...
PAUSE_SECONDS = 0.5
# ...or when it gets this long.
MAX_PHRASE_SECONDS = 8.0
# Shorter sounds (a cough, a click) are ignored.
MIN_SPEECH_SECONDS = 0.4
# Speech is this many times louder than the room's background noise,
# and never quieter than MIN_SPEECH_LEVEL (samples from -1 to 1).
SPEECH_OVER_NOISE = 3.0
MIN_SPEECH_LEVEL = 0.01
# A phrase that waited longer than this (counted from when the models
# were ready) is dropped, so that a delay never builds up.
MAX_WAIT_SECONDS = 8.0
# The models are unloaded after this long without a call.
IDLE_UNLOAD_SECONDS = 180
# Translated speech is sent at this rate (smaller than the voice's own).
OUTPUT_RATE = 16000
PING_SECONDS = 20


def load_settings():
    """Read speech/worker.env, then the environment."""

    path = os.path.join(HERE, "worker.env")

    if os.path.exists(path):
        with open(path, encoding="utf-8") as env:
            for line in env:
                line = line.strip()

                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    os.environ.setdefault(key.strip(), value.strip())

    url = os.environ.get("TWOHOBBY_INTERPRETER_URL")
    token = os.environ.get("TWOHOBBY_INTERPRETER_TOKEN")

    if not url or not token:
        sys.exit(
            "Set TWOHOBBY_INTERPRETER_URL and TWOHOBBY_INTERPRETER_TOKEN "
            "in speech/worker.env"
        )

    return url, token


def to_wav_base64(samples, rate):
    """int16 samples -> base64 WAV at OUTPUT_RATE."""

    audio = samples.astype(np.float32) / 32768.0
    audio = resample(audio, rate, OUTPUT_RATE)
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)

    buffer = io.BytesIO()

    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(OUTPUT_RATE)
        out.writeframes(pcm.tobytes())

    return base64.b64encode(buffer.getvalue()).decode("ascii")


# The engine process

_engine = None

WARM_UP_SAMPLES = {
    "en": "Hello, how are you today? Let's meet tomorrow.",
    "ru": "Здравствуйте, как у вас дела? Давайте встретимся завтра.",
    "kk": "Сәлеметсіз бе, қалыңыз қалай? Ертең кездесейік.",
    "sv": "Hej, hur mår du i dag? Vi ses i morgon.",
}


def exit_with_parent(parent):
    """End the engine process (and free its memory) if we are stopped."""

    while os.getppid() == parent:
        time.sleep(2)

    os._exit(0)


def load_engine(parent):
    """
    Load the models and run every step once on real speech, so the
    first phrase of a call is as fast as the rest.
    """

    global _engine

    threading.Thread(
        target=exit_with_parent, args=(parent,), daemon=True
    ).start()

    started = time.monotonic()
    timings = {}

    from engine import SpeechEngine

    _engine = SpeechEngine()
    _engine.translate("Hello.", "ru", source="en")
    timings["translation"] = time.monotonic() - started
    _engine.transcribe(np.zeros(SAMPLE_RATE, dtype=np.float32), "en")
    timings["speech"] = time.monotonic() - started - timings["translation"]

    # One real phrase through speech recognition, and one sentence into
    # each language, is enough for full speed.
    speech, rate = _engine.speak(WARM_UP_SAMPLES["en"], "en")
    _engine.transcribe(
        resample(speech.astype(np.float32) / 32768.0, rate, SAMPLE_RATE),
        "en",
    )

    for language, text in WARM_UP_SAMPLES.items():
        _engine.speak(text, language)
        _engine.translate(
            WARM_UP_SAMPLES["en"] if language != "en"
            else WARM_UP_SAMPLES["ru"],
            language,
        )

    timings["warm up"] = (
        time.monotonic() - started
        - timings["translation"] - timings["speech"]
    )
    return timings


def interpret(audio, source, target):
    return _engine.interpret(audio, source, target)


class Stream:
    """The audio of one speaker for one listener, cut into phrases."""

    def __init__(self, header):
        self.header = header
        self.parts = []
        self.samples = 0
        self.speech_samples = 0
        self.last_audio = time.monotonic()
        self.last_speech = 0.0
        # Background noise level, learnt from the quieter moments.
        self.noise = MIN_SPEECH_LEVEL / SPEECH_OVER_NOISE

    def add(self, audio):
        level = float(np.sqrt(np.mean(audio ** 2))) if len(audio) else 0.0
        now = time.monotonic()

        self.parts.append(audio)
        self.samples += len(audio)
        self.last_audio = now

        threshold = max(MIN_SPEECH_LEVEL, self.noise * SPEECH_OVER_NOISE)

        if level >= threshold:
            self.speech_samples += len(audio)
            self.last_speech = now
            # Creep up slowly, in case the "speech" is a steady noise.
            self.noise += (level - self.noise) * 0.02
        else:
            self.noise += (level - self.noise) * 0.2

    def phrase_ready(self, now):
        if not self.speech_samples:
            # Only quiet so far: keep at most a second of it.
            if self.samples > SAMPLE_RATE:
                self.reset()
            return False

        # The browser stops sending during silence, so this also ends a
        # phrase when nothing new arrives.
        return (
            self.samples >= MAX_PHRASE_SECONDS * SAMPLE_RATE
            or now - self.last_speech >= PAUSE_SECONDS
        )

    def take(self):
        audio = np.concatenate(self.parts) if self.parts else np.zeros(0)
        speech = self.speech_samples / SAMPLE_RATE
        self.reset()
        return audio.astype(np.float32), speech

    def reset(self):
        self.parts = []
        self.samples = 0
        self.speech_samples = 0


class Translator:
    def __init__(self, url, token):
        self.url = url
        self.token = token
        self.streams = {}
        self.jobs = asyncio.Queue()
        # The engine process, while the models are loaded.
        self.pool = None
        self.ready = None
        self.ready_at = 0.0
        self.busy = False
        self.last_call = 0.0

    def wake(self):
        """Start loading the models, unless they are loaded already."""

        self.last_call = time.monotonic()

        if self.pool is not None:
            return

        log.info("A call: loading the models…")
        self.pool = concurrent.futures.ProcessPoolExecutor(
            max_workers=1,
            mp_context=multiprocessing.get_context("spawn"),
        )
        started = time.monotonic()
        loop = asyncio.get_running_loop()
        self.ready = loop.run_in_executor(self.pool, load_engine, os.getpid())

        def loaded(future):
            if future.cancelled() or future.exception():
                log.error("Could not load the models: %s", future.exception())
                return

            self.ready_at = time.monotonic()
            log.info(
                "Models ready in %.0fs (%s)",
                self.ready_at - started,
                ", ".join(
                    "%s %.0fs" % item for item in future.result().items()
                ),
            )

        self.ready.add_done_callback(loaded)

    async def sleep_when_idle(self):
        """Free the memory a few minutes after the last call."""

        while True:
            await asyncio.sleep(15)

            idle = time.monotonic() - self.last_call

            if (
                self.pool is not None
                and not self.busy
                and self.jobs.empty()
                and not self.streams
                and idle > IDLE_UNLOAD_SECONDS
            ):
                self.unload("no call for %ds" % idle)

    def unload(self, reason):
        pool, self.pool, self.ready = self.pool, None, None

        if pool is not None:
            log.info("Unloading the models (%s)", reason)
            pool.shutdown(wait=False, cancel_futures=True)

    async def run(self):
        delay = 2
        asyncio.get_running_loop().create_task(self.sleep_when_idle())

        while True:
            try:
                async with websockets.connect(
                    self.url,
                    additional_headers={"X-Interpreter-Token": self.token},
                    max_size=2 ** 22,
                    ping_interval=PING_SECONDS,
                ) as socket:
                    log.info("Connected to %s", self.url)
                    delay = 2
                    await asyncio.gather(
                        self.receive(socket),
                        self.cut_phrases(),
                        self.translate(socket),
                        self.say_hello(socket),
                    )
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001 - reconnect on anything
                log.warning(
                    "Connection lost (%s); retrying in %ss", error, delay
                )
                self.streams.clear()
                await asyncio.sleep(delay)
                delay = min(delay * 2, 60)

    async def say_hello(self, socket):
        while True:
            await socket.send(json.dumps({"type": "ping"}))
            await asyncio.sleep(PING_SECONDS)

    async def receive(self, socket):
        async for message in socket:
            if isinstance(message, str):
                try:
                    kind = json.loads(message).get("type")
                except (ValueError, AttributeError):
                    continue

                if kind == "wake":
                    self.wake()
                continue

            if len(message) < 4:
                continue

            # Audio means a call, even if its "wake" was missed.
            self.wake()

            (size,) = struct.unpack(">I", message[:4])
            header = json.loads(message[4:4 + size])
            pcm = np.frombuffer(message[4 + size:], dtype=np.int16)

            key = (
                header["call_id"], header["speaker"], header["listener"],
            )
            stream = self.streams.get(key)

            if stream is None:
                stream = self.streams[key] = Stream(header)

            # The language choice can change during the call.
            stream.header = header
            stream.add(pcm.astype(np.float32) / 32768.0)

    async def cut_phrases(self):
        while True:
            await asyncio.sleep(0.15)
            now = time.monotonic()

            for key, stream in list(self.streams.items()):
                if stream.phrase_ready(now):
                    audio, speech = stream.take()

                    if speech >= MIN_SPEECH_SECONDS:
                        await self.jobs.put(
                            (dict(stream.header), audio, time.monotonic())
                        )

                # Forget streams of calls that have stopped sending.
                if now - stream.last_audio > 120:
                    del self.streams[key]

    async def translate(self, socket):
        while True:
            header, audio, queued = await self.jobs.get()

            self.wake()
            ready = self.ready

            try:
                # Speech from the first seconds waits for the models.
                await ready
            except Exception:  # noqa: BLE001 - logged in wake()
                self.unload("loading failed")
                continue

            waited = time.monotonic() - max(queued, self.ready_at)

            if waited > MAX_WAIT_SECONDS:
                log.info("Dropped a phrase that waited %.1fs", waited)
                continue

            started = time.perf_counter()

            self.busy = True

            try:
                result = await asyncio.get_running_loop().run_in_executor(
                    self.pool,
                    interpret,
                    audio,
                    header.get("source"),
                    header["target"],
                )
            except concurrent.futures.process.BrokenProcessPool:
                log.error("The engine process stopped; it will restart")
                self.unload("engine stopped")
                continue
            except Exception:  # noqa: BLE001 - one bad phrase must not stop us
                log.exception("Could not translate a phrase")
                continue
            finally:
                self.busy = False

            if not result or not result["translation"]:
                continue

            await socket.send(json.dumps({
                "type": "result",
                "room": header["room"],
                "call_id": header["call_id"],
                "speaker": header["speaker"],
                "listener": header["listener"],
                "text": result["text"],
                "translation": result["translation"],
                "language": result["language"],
                "target": header["target"],
                # The listener hears only this, never the original voice.
                "audio": to_wav_base64(
                    result["audio"], result["sample_rate"]
                ),
            }))

            timings = result["timings"]
            log.info(
                "%s→%s in %.1fs (hear %.1f, translate %.1f, voice %.1f, "
                "waited %.1f): %r → %r",
                result["language"],
                header["target"],
                time.perf_counter() - started,
                timings["stt"],
                timings["translate"],
                timings["tts"],
                waited,
                result["text"][:60],
                result["translation"][:60],
            )


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(message)s",
        datefmt="%H:%M:%S",
    )
    url, token = load_settings()
    asyncio.run(Translator(url, token).run())


if __name__ == "__main__":
    main()
