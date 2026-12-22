# Third-party software, models and data

Song Decomposer's own code is MIT-licensed (see [LICENSE](LICENSE)). It builds on the work below. None of the
models or datasets are stored in this repository: models are downloaded on first use and checked against a
pinned hash (`src/decomposer/core/weights.py`); evaluation datasets are downloaded on request
(`decomposer data fetch <name>`) into `~/.cache/song-decomposer/datasets` and are never redistributed.

## Models

| Model | Used for | Source | License |
|---|---|---|---|
| Demucs v4 (`htdemucs`) | Source separation into drums, bass, vocals, other | [facebookresearch/demucs](https://github.com/facebookresearch/demucs) | MIT (code and released weights; see upstream) |
| Beat This! (`small0`) | Neural beat and downbeat evidence | [CPJKU/beat_this](https://github.com/CPJKU/beat_this) | See upstream repository |

## Main libraries

NumPy, SciPy, librosa, soundfile/libsndfile, pyloudnorm, mido, pydantic, Typer, Rich, PyTorch (optional),
FastAPI, Uvicorn; in the web UI React and Vite. Each is used under its own license (BSD, ISC, MIT, LGPL for
libsndfile as a dynamically loaded library).

## Evaluation data (not included)

| Dataset | What it measures here | Source | License / terms |
|---|---|---|---|
| Groove MIDI Dataset (GMD) | Microtiming, swing, feel, drum transcription against real drummers | [Magenta](https://magenta.tensorflow.org/datasets/groove) | CC BY 4.0 |
| GTZAN, with beat/key annotations | Tempo, downbeat, metre and key across ten genres | [marsyas/gtzan](https://huggingface.co/datasets/marsyas/gtzan); annotations via [beat_this](https://github.com/CPJKU/beat_this) and mirdata | Research use; audio copyright belongs to its owners |
| GiantSteps+ Key | Key and tempo on electronic music (Beatport previews) | [Zenodo 1095691](https://zenodo.org/records/1095691) | CC BY-SA 4.0 (annotations); previews for research |
| Ballroom | Metre and Latin/dance patterns | [MTG, ISMIR 2004](https://mtg.upf.edu/ismir2004/contest/tempoContest/) | Research use |
| BabySlakh | Bass transcription against the MIDI the songs were rendered from | [Zenodo 4603870](https://zenodo.org/records/4603870) | CC BY 4.0 |
