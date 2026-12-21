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

Then store the translation model in bfloat16 once, which halves its size
(5.5 GB) and its loading time; the engine uses this copy when it exists:

```sh
cd speech && .venv/bin/python -I -c "
import torch
from transformers import T5ForConditionalGeneration as M, T5Tokenizer as T
s, d = 'models/madlad400-3b-mt', 'models/madlad400-3b-mt-bf16'
M.from_pretrained(s, torch_dtype=torch.bfloat16).save_pretrained(d)
T.from_pretrained(s).save_pretrained(d)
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
between people who chose different site languages. It needs
`speech/worker.env` (kept out of git):

```sh
TWOHOBBY_INTERPRETER_URL=wss://twohobby-978688a704ee.herokuapp.com/ws/interpreter/
TWOHOBBY_INTERPRETER_TOKEN=<same value as INTERPRETER_TOKEN on Heroku>
```

Set the same token on Heroku once:

```sh
heroku config:set -a twohobby INTERPRETER_TOKEN=<token from worker.env>
```

Then make the Mac start it at every login:

```sh
speech/install_translator.sh            # speech/install_translator.sh uninstall to remove
tail -f ~/Library/Logs/twohobby-translator.log
```

The first time, macOS asks whether python3 may access the Desktop
folder: allow it. Between calls only a small program runs. When someone
presses Call, the models load while the phone rings (15–35 seconds);
speech from before they are ready is translated as soon as they are.
Three minutes after the last call they are unloaded again. While the
translator runs, the Mac does not sleep on its own when plugged in.

While it is not running, calls say the translator is offline and
people hear the original voice. Only run one worker at a time.
