# TwoHobby speech engine

Live call interpreter for Russian, Kazakh, English and Swedish:
speech → text → translation → speech. It runs on our own Mac with
free open-source models; no paid API and no outside AI service.

| Step           | Model                          | Licence    |
| -------------- | ------------------------------ | ---------- |
| Speech-to-text | Whisper large-v3-turbo (MLX)   | MIT        |
| Translation    | MADLAD-400 3B (google/madlad400-3b-mt) | Apache-2.0 |
| Voices         | Piper voices (see each `MODEL_CARD` in `models/piper`) | per voice |

NLLB was not used: its licence forbids commercial use.

## Setup (Apple Silicon Mac)

```sh
python3 -m venv speech/.venv
speech/.venv/bin/pip install mlx-whisper piper-tts "transformers<5" \
    sentencepiece torch websockets numpy soundfile
```

Models (about 14 GB) go in `speech/models/` (not in git):

```sh
cd speech && .venv/bin/python -I -c "
from huggingface_hub import snapshot_download as d
d('rhasspy/piper-voices', local_dir='models/piper', allow_patterns=['kk/kk_KZ/*','sv/sv_SE/*','ru/ru_RU/irina/medium/*','ru/ru_RU/denis/medium/*','en/en_US/lessac/medium/*'])
d('mlx-community/whisper-large-v3-turbo', local_dir='models/whisper-large-v3-turbo')
d('google/madlad400-3b-mt', local_dir='models/madlad400-3b-mt', allow_patterns=['*.json','*.model','*.safetensors','LICENSE*','README*'])
"
```

## Testing quality

```sh
speech/.venv/bin/python speech/test_engine.py
```

Put real recordings in `speech/test-audio/` named `kk_something.wav`,
`ru_something.wav` and so on; results are saved to
`speech/test-audio/out/`.

## Live call translation (the worker)

`speech/worker.py` connects this Mac to the site and translates calls
for people who turn on 🌐 Translate. It needs `speech/worker.env`
(kept out of git):

```sh
TWOHOBBY_INTERPRETER_URL=wss://twohobby-978688a704ee.herokuapp.com/ws/interpreter/
TWOHOBBY_INTERPRETER_TOKEN=<same value as INTERPRETER_TOKEN on Heroku>
```

Set the same token on Heroku once:

```sh
heroku config:set -a twohobby INTERPRETER_TOKEN=<token from worker.env>
```

Then start it (models load in about a minute) and leave it running:

```sh
speech/.venv/bin/python speech/worker.py
```

While it is not running, the Translate button tells people the
translator is offline. Only run one worker at a time.
