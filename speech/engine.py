"""
TwoHobby speech engine: speech -> text -> translation -> speech.

Runs entirely on our own machine with open-source models stored in
speech/models/ (see speech/README.md). Nothing is sent to any
outside service.

- Speech-to-text: Whisper large-v3-turbo (mlx-whisper, Apple GPU)
- Translation:    MADLAD-400 3B (Apache-2.0)
- Text-to-speech: Piper voices
"""

import glob
import os
import re
import threading
import time

import numpy as np

MODELS_DIR = os.environ.get(
    "TWOHOBBY_SPEECH_MODELS",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "models"),
)

LANGUAGES = ("ru", "kk", "en", "sv")
SAMPLE_RATE = 16000
SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")

# Preferred Piper voice per language (first one found is used).
VOICES = {
    # Voices with clear licences (CC0 / CC BY 4.0) only.
    "ru": ["ru_RU-denis-medium"],
    "kk": ["kk_KZ-issai-high", "kk_KZ-raya-x_low", "kk_KZ-iseke-x_low"],
    "en": ["en_GB-alba-medium", "en_US-libritts_r-medium"],
    "sv": ["sv_SE-nst-medium"],
}


def resample(audio, rate_from, rate_to=SAMPLE_RATE):
    """Linear resampling; good enough for speech recognition."""

    if rate_from == rate_to or not len(audio):
        return audio.astype(np.float32)

    duration = len(audio) / rate_from
    target = np.linspace(0, duration, int(duration * rate_to), endpoint=False)
    source = np.arange(len(audio)) / rate_from
    return np.interp(target, source, audio).astype(np.float32)


class SpeechEngine:
    def __init__(self, models_dir=MODELS_DIR):
        self.models_dir = models_dir
        self.whisper_path = os.path.join(models_dir, "whisper-large-v3-turbo")
        # A copy already stored in bfloat16 loads twice as fast
        # (see speech/README.md); the original is used if it is missing.
        madlad = os.path.join(models_dir, "madlad400-3b-mt")
        self.madlad_path = (
            madlad + "-bf16" if os.path.isdir(madlad + "-bf16") else madlad
        )
        self._voices = {}
        self._translator = None
        self._lock = threading.Lock()

    # Speech-to-text

    def transcribe(self, audio, language=None):
        """
        audio: float32 mono samples at 16 kHz.
        language: expected language code, or None to detect it.
        Returns (text, detected_language).
        """

        import mlx_whisper

        if language not in LANGUAGES:
            language = None

        result = mlx_whisper.transcribe(
            audio,
            path_or_hf_repo=self.whisper_path,
            language=language,
            # One pass only: retrying at higher temperatures is slow.
            temperature=0.0,
            condition_on_previous_text=False,
            verbose=None,
        )
        detected = result.get("language") or language

        # Noise is often "heard" as a short stock phrase; drop text the
        # model itself thinks is not speech.
        segments = [
            segment for segment in result.get("segments", [])
            if segment.get("no_speech_prob", 0) < 0.6
        ]
        text = " ".join(
            segment.get("text", "").strip() for segment in segments
        ).strip()
        return text, detected

    # Translation

    def _load_translator(self):
        if self._translator is None:
            import torch
            from transformers import T5ForConditionalGeneration, T5Tokenizer

            device = "mps" if torch.backends.mps.is_available() else "cpu"
            tokenizer = T5Tokenizer.from_pretrained(self.madlad_path)
            model = T5ForConditionalGeneration.from_pretrained(
                self.madlad_path,
                torch_dtype=torch.bfloat16,
            ).to(device)
            model.eval()
            self._translator = (tokenizer, model, device)

        return self._translator

    def _translate_one(self, sentence, target):
        import torch

        tokenizer, model, device = self._load_translator()
        inputs = tokenizer(
            f"<2{target}> {sentence}",
            return_tensors="pt",
        ).to(device)

        with torch.inference_mode():
            output = model.generate(
                **inputs,
                max_new_tokens=160,
                # Greedy: as good for short phrases and much faster.
                num_beams=1,
            )

        return tokenizer.decode(output[0], skip_special_tokens=True).strip()

    def translate(self, text, target, source=None):
        """
        Sentence by sentence (the model tends to drop sentences when
        given several at once). Pairs without English go through
        English, which the model translates much more reliably.
        """

        if not text or target not in LANGUAGES or source == target:
            return text

        sentences = [
            part.strip()
            for part in SENTENCE_END.split(text)
            if part.strip()
        ]
        pivot = source not in (None, "en") and target != "en"
        result = []

        for sentence in sentences:
            if pivot:
                sentence = self._translate_one(sentence, "en")
            result.append(self._translate_one(sentence, target))

        return " ".join(result)

    # Text-to-speech

    def _voice(self, language):
        if language not in self._voices:
            from piper import PiperVoice

            for name in VOICES[language]:
                found = glob.glob(
                    os.path.join(
                        self.models_dir, "piper", "**", f"{name}.onnx"
                    ),
                    recursive=True,
                )

                if found:
                    self._voices[language] = PiperVoice.load(found[0])
                    break
            else:
                raise RuntimeError(f"No Piper voice for {language}")

        return self._voices[language]

    def speak(self, text, language):
        """Returns (int16 numpy samples, sample_rate)."""

        voice = self._voice(language)
        chunks = []
        rate = voice.config.sample_rate

        for chunk in voice.synthesize(text):
            chunks.append(
                np.frombuffer(chunk.audio_int16_bytes, dtype=np.int16)
            )
            rate = chunk.sample_rate

        audio = np.concatenate(chunks) if chunks else np.zeros(0, np.int16)
        return audio, rate

    # Whole pipeline

    def interpret(self, audio, source, target):
        """
        One spoken phrase in `source` language -> text and speech in
        `target` language. Models run one request at a time.
        """

        with self._lock:
            timings = {}
            start = time.perf_counter()
            text, detected = self.transcribe(audio, source)
            timings["stt"] = time.perf_counter() - start

            if not text:
                return None

            start = time.perf_counter()
            translated = (
                self.translate(text, target, source=detected)
            )
            timings["translate"] = time.perf_counter() - start

            start = time.perf_counter()
            speech, rate = self.speak(translated, target)
            timings["tts"] = time.perf_counter() - start

            return {
                "text": text,
                "language": detected,
                "translation": translated,
                "target": target,
                "audio": speech,
                "sample_rate": rate,
                "timings": timings,
            }
