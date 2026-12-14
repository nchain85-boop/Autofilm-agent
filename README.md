---
title: AutoFilm Agent
emoji: 🎬
colorFrom: yellow
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
short_description: Automated AI film crew, from brief to reviewed film
---

# AutoFilm Agent

A fully automated generative film crew. You write a one-line brief, press one button,
and a team of AI agents makes a short film from it, then reviews it:

**brief → script → cast & sets → voices → shot list → lighting → storyboards & prompts →
Blender white-model previs → final film → AI critic → automatic re-cut**

Each role is a separate agent with its own job and its own (swappable) AI provider. A
**Director** runs them in order, checks each hand-off, and when the critic finds problems
the crew can fix, routes those notes back to the right agent and re-renders only the
shots that changed. Everything runs on one machine in a few minutes, with **no API keys**:
each role has a built-in offline engine, and adding a key upgrades that role to a real model.

## Quick start

Requirements: Python 3.11+, `ffmpeg`, and (for offline voices) `espeak-ng`.
Blender is optional.

```sh
pip install -r requirements.txt
python -m autofilm serve            # open http://127.0.0.1:8000
# or, without the web UI:
python -m autofilm run "A lighthouse keeper finds a message from her future self" --genre sci-fi --duration 120
```

With Docker:

```sh
docker build -t autofilm .
docker run -p 7860:7860 autofilm          # open http://127.0.0.1:7860
```

### Deploy online (Hugging Face Spaces, free)

The repo is ready to run as a Docker Space (the block at the top of this README is the
Space config). A GitHub Action (`.github/workflows/deploy-hf.yml`) pushes every commit on
`main` to the Space:

1. On huggingface.co create a Space: SDK **Docker**, template **Blank**, hardware
   **CPU basic (free)**.
2. Create a Hugging Face access token with **write** permission (Settings → Access Tokens).
3. In this GitHub repo: Settings → Secrets and variables → Actions → add the secret
   `HF_TOKEN` (the token) and the variable `HF_SPACE` (e.g. `your-name/autofilm-agent`).
4. Run the "Deploy to Hugging Face" workflow (Actions tab), or push to `main`.

API keys for real models go in the Space's Settings → Variables and secrets
(`OPENAI_API_KEY`, ...). Runs are stored in `/tmp`, so they disappear when the Space restarts.

On macOS: `brew install ffmpeg espeak-ng`. On Ubuntu: `sudo apt install ffmpeg espeak-ng`.
On Windows: install ffmpeg and espeak-ng and make sure both are on `PATH`.

## The crew

| # | Agent | Produces | Default AI (when a key is set) | Offline engine |
|---|---|---|---|---|
| 1 | Screenwriter | Screenplay: beats, scenes, action, dialogue | GPT | Story engine that reads the brief's setting, job and key object and builds a five-beat script |
| 2 | Casting & Production Designer | Characters, sets with props, blocking marks per scene | GPT | Procedural casting, set dressing and blocking |
| 3 | Voice Actor | One audio clip per line | OpenAI TTS | espeak-ng with a voice and pitch per character |
| 4 | Cinematographer | Shot list: type, lens, move, duration | Claude | Coverage rules (establishing, singles, over-shoulders, inserts) timed to the real voice clips |
| 5 | Lighting Designer | Key/fill, colour temperature, sky, fog, grade per scene | Claude | Time-of-day and mood lighting tables |
| 6 | Storyboard Artist | Image + video prompt per shot, storyboard frame | Gemini image ("Nano Banana") or GPT Image | Pencil-sketch boards drawn from the white-model key frame |
| 7 | Previs | White-model animation of every shot | Blender (Workbench) | Built-in numpy/Pillow white-model renderer |
| 8 | Editor & Finisher | Final film: graded, subtitled, title, credits, voices, score, ambience | (video-to-video model slot) | Re-renders the white-model scenes with materials and lighting, grades and mixes |
| 9 | AI Critic | Score /100 across 7 categories, shot-level notes with timecodes | Claude | Rubric that measures the cut and actually decodes the film to check exposure |
| 10 | Director's revision | Re-cut film v2 and new score | — | Routes each fix to the agent that owns it (cut notes to the cinematographer, exposure notes to the lighting designer) |

### What makes it "intelligent end to end"

* **Strict contracts.** Every hand-off is a pydantic model (`autofilm/models.py`). Any
  provider can fill a role as long as its JSON validates; invalid answers are retried, then
  the agent falls back to its offline engine, so a run never dies halfway.
* **Gates before expensive steps.** The Director checks the script (beats, runtime) and the
  shot list (every line covered, 180-degree rule) before anything is rendered.
* **Real timing.** Voices are recorded before the shot list, so shots are cut to the actual
  length of each spoken line.
* **Geometry is solved, not guessed.** The cinematographer (human-like choices: shot type,
  lens, move) never places the camera directly; `render/camera.py` solves positions from
  the blocking and enforces the 180-degree rule.
* **One scene description, three renderers.** Blender, the built-in renderer and the
  browser's live three.js viewer all read the same `stage.json`.
* **Closed review loop.** The critic's notes carry fixes such as `split:S012`, `vary:S020`
  or `brighten:SC03`. The Director routes each one to the agent that owns it (cinematographer
  or lighting designer), re-renders only the shots that changed (renders are cached by
  content), and re-scores. The UI shows v1 against v2.

## Turning on real AI

Copy `.env.example`, set any of `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`,
and export them before starting. Roles switch automatically using the preference order in
`autofilm/config.py`, and you can pin any role, e.g. `AUTOFILM_ROLE_CRITIC=gemini`.
Model ids change often, so they are env vars too (`OPENAI_TEXT_MODEL`, `GEMINI_IMAGE_MODEL`...).
The real-provider adapters are written against the vendors' public REST APIs but have not
been exercised with live keys yet; check the model names against each vendor's docs.

## Blender

If Blender is on `PATH` (or at the default macOS/Windows location, or `BLENDER=/path`),
the Previs agent runs `autofilm/render/blender_previs.py` headless. It builds each scene,
animates walks and shot cameras, renders with the Workbench engine (grey clay, outlines,
cavity) and saves an editable `.blend` per scene in `runs/<id>/previs/blender/`.

## The 10-minute budget

The assignment target is that a whole run, brief to reviewed film, finishes in under ten
minutes. The UI shows a run clock against a 10:00 budget. Measured in offline mode on a 4-core
machine with no GPU:

| Film length | First cut | With the automatic re-cut |
|---|---|---|
| 2 minutes | about 1.5 min | about 2.5 min |
| 10 minutes (158 shots) | 5 min 42 s | 8 min 30 s |

The Director also watches the clock: before a re-cut it estimates the cost from this run's
own render times, and skips the re-cut (keeping the notes) if it would overrun the budget.
Change the budget with `AUTOFILM_BUDGET_S`. Rendering is parallel
across CPU cores, and revisions only re-render changed shots.

## Project layout

```
autofilm/
  director.py        orchestrator: stages, gates, revision loop, events
  models.py          data contracts between agents
  config.py          role -> provider mapping, model ids, Blender detection
  agents/            one file per crew member (+ lexicon for the offline story engine)
  providers/         OpenAI / Anthropic / Gemini text, image and speech adapters
  render/            camera solver, white-model renderer, Blender script, audio, ffmpeg
  server.py          FastAPI app + server-sent events
web/                 single-page UI (vanilla JS) + three.js live white-model viewer
tests/               pytest suite (fast, offline)
runs/<id>/           every output of every run (data/*.json, boards, previs, final film)
```

## Tests

```sh
pip install pytest
pytest -q
```
