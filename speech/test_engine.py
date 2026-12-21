"""
Quality and speed test for the speech engine.

    speech/.venv/bin/python speech/test_engine.py

1. Synthetic test: sample phrases are spoken by Piper, then
   recognised, translated into the other three languages and spoken
   again.
2. Real recordings: any WAV files in speech/test-audio/ named
   <language>_<anything>.wav (for example kk_greeting.wav) are
   interpreted into the other three languages.

Results are written to speech/test-audio/out/ to listen to.
"""

import glob
import os
import sys
import time

import numpy as np
import soundfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine import LANGUAGES, SpeechEngine, resample  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
AUDIO_DIR = os.path.join(HERE, "test-audio")
OUT_DIR = os.path.join(AUDIO_DIR, "out")

PHRASES = {
    "ru": "Здравствуйте! Я подъеду через десять минут, ждите у входа.",
    "kk": "Сәлеметсіз бе! Мен он минуттан кейін келемін, кіреберісте күтіңіз.",
    "en": "Hello! I will arrive in ten minutes, please wait at the entrance.",
    "sv": "Hej! Jag kommer om tio minuter, vänta vid entrén.",
}


def run(engine, label, audio, source):
    print(f"\n=== {label} ({source}, {len(audio) / 16000:.1f} s of speech)")

    for target in LANGUAGES:
        if target == source:
            continue

        start = time.perf_counter()
        result = engine.interpret(audio, source, target)
        total = time.perf_counter() - start

        if not result:
            print(f"  -> {target}: (nothing recognised)")
            continue

        t = result["timings"]
        print(
            f"  heard [{result['language']}]: {result['text']}\n"
            f"  -> {target}: {result['translation']}\n"
            f"     {total:.2f} s total (speech-to-text {t['stt']:.2f}, "
            f"translate {t['translate']:.2f}, voice {t['tts']:.2f})"
        )
        soundfile.write(
            os.path.join(OUT_DIR, f"{label}_to_{target}.wav"),
            result["audio"],
            result["sample_rate"],
        )


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    engine = SpeechEngine()

    print("Loading models (first run is slow)...")
    start = time.perf_counter()
    engine.translate("hello", "ru")
    for language in LANGUAGES:
        engine.speak("test", language)
    engine.transcribe(np.zeros(16000, np.float32), "en")
    print(f"Models ready in {time.perf_counter() - start:.1f} s")

    for source, phrase in PHRASES.items():
        speech, rate = engine.speak(phrase, source)
        audio = resample(speech.astype(np.float32) / 32768, rate)
        soundfile.write(
            os.path.join(OUT_DIR, f"synthetic_{source}.wav"), speech, rate
        )
        run(engine, f"synthetic_{source}", audio, source)

    for path in sorted(glob.glob(os.path.join(AUDIO_DIR, "*.wav"))):
        name = os.path.splitext(os.path.basename(path))[0]
        source = name.split("_")[0]

        if source not in LANGUAGES:
            print(f"\nSkipping {name}: name must start with ru_, kk_, en_ or sv_")
            continue

        audio, rate = soundfile.read(path, dtype="float32", always_2d=True)
        run(engine, name, resample(audio.mean(axis=1), rate), source)


if __name__ == "__main__":
    main()
