# SightTrack: project workflow

How the project is built: decisions, architecture, milestones and evaluation. It started as
SPYDER, a team project; this version is SightTrack. The Python package is still called
`spyderweb`, and the commands are still `spyderweb` and `spydercam`.

What SightTrack does today, and how to install it: [`README.md`](../README.md).

---

## 1. Decisions log

### 1.1 From the planning session (2026-10-18)

These are kept as they were decided. Section 1.2 lists the ones that changed later.

| # | Decision |
|---|---|
| D1 | The **problem statement is fixed**; tools and techniques may change. |
| D2 | **No calendar.** Work follows ordered milestones with exit gates (§8), in standard professional order. |
| D3 | Hardware: **MacBook Air M2, 16 GB / 256 GB** plus **free Google Colab**. The college GPU may be used later. |
| D4 | **Inference only.** No training or fine-tuning; all models are pretrained. The friends gallery is used only to tune settings (K, quality gate, τ) on a validation split and to report results on a test split. |
| D5 | If time runs short, protect the degradation curves (E2) and calibration (E6). Cut in this order: ONVIF → QMUL-SurvFace → PAR polish → stream robustness. |
| D6 | Volunteers: target 30–40, **minimum 25**, recruited from classmates with written consent. TinyFace makes up the rest of the mated searches. |
| D7 | Private GitHub repo with Aman and Ayush as collaborators. **Data never goes public.** |
| D8 | **Ankit writes all code.** Aman and Ayush review, research, help collect data and run experiments. The code must be clean, readable and easy to install. |
| D9 | Environment: `uv` + Python 3.11 + project `.venv`; `onnxruntime` (CoreML/CPU), PyTorch MPS, `faiss-cpu`. A single `device` config key switches between `mps`, `cuda` and `cpu`. |
| D10 | **Data lives only on Ankit's machine.** Colab gets only public benchmark data (TinyFace), and only embeddings come back. |
| D11 | Rollout of sources: **MVP = recorded video replayed live + Mac built-in camera** → later an Android phone as a simulated CCTV camera (IP Webcam app) → later real CCTV over RTSP. |
| D12 | **Track-level matching.** A face tracker groups frames, so one person walking past counts as one candidate, represented by their best frame. |
| D13 | E9 (super-resolution before embedding) is a **stretch** experiment. |
| D14 | Subgroups reported: self-reported **gender** and **eyewear** only, both optional, with group sizes stated. |
| D15 | Distractors / non-mated set: the **TinyFace distractor set**. |
| D16 | Language: enrolled people are **subjects**, and matches are **"CANDIDATE MATCH — UNVERIFIED"**. No "criminal" framing anywhere in the code, UI or report. |
| D17 | Frontend: **React + TypeScript + Vite + Tailwind + Framer Motion**. Backend: **FastAPI** with REST, WebSocket (alerts, progress) and MJPEG (video). |
| D18 | Enrolment is **one photo by default** (one shot). Using several photos is an experiment (E3b), not the default. |
| D19 | Alerts: **one per track**, updated in place with the best frame, with a **60 s cooldown** per subject per source. |
| D20 | Web lookup of matched people is **future work only**, never built. |
| D21 | Name: **SPYDER**. Python package `spyderweb`; CLI commands `spyderweb` and `spydercam` (live shortcut). Both names were confirmed free on PyPI. |
| D22 | **Quick-scan:** a photo uploaded during a live session is armed on the live feeds **from that moment on** (past live footage is not stored, so it isn't searched). The operator can then choose recorded videos to scan as well. |
| D23 | **Minimal storage + garbage collection.** No raw live video is stored. Non-matching live faces are discarded immediately, and only alert evidence persists. Recorded-video indexes are a cache that gets purged. |
| D24 | Default recognizer is **ArcFace R50** (InsightFace `buffalo_l`: SCRFD-10G detector + `w600k_r50`), not R100. Only the two needed ONNX files are kept, checksum-pinned. |
| D25 | `device: auto` → CoreML on Mac (~5× faster than CPU on the M2: 82 vs 431 ms per 1280×886 frame), CUDA if present, else CPU. Falls back to CPU if CoreML fails to start. |
| D26 | Match threshold is a **provisional fixed 0.36** until calibration in M5. Face quality is a provisional heuristic (detector score × size × sharpness). |
| D27 | An alert's best face is replaced only on a clear improvement (similarity +0.02, or quality +5% at similar similarity) so frame jitter doesn't rewrite evidence; alert stats (frames seen, time in view) are still updated on every sighting. |
| D28 | SFace runs via OpenCV (128-d); AdaFace runs from an ONNX export made once on Colab (`scripts/export_adaface_onnx.py`) so PyTorch is never needed locally. Templates are stored **per model** and rebuilt from the stored reference photo when the model changes. |
| D29 | Calibration is saved only when there are enough non-mated searches (≥ 10 / FPIR) unless `--allow-unreliable`; an unreliable calibration is never used for matching. |
| D30 | Appearance description v1 = dominant clothing colour from body regions estimated from the face box (no download, explainable); refuses below threshold. |
| D31 | Live alerts: one alert manager per source survives replay loops and reconnects; cooldowns use the wall clock; alert numbers come from one shared sequence. Replayed recordings loop like a CCTV feed. |
| D32 | Reusable evaluation code lives in the package (`spyderweb.evaluation`: metrics, degradation, gallery, protocol, TinyFace, super-resolution); `eval/experiments/` only holds the experiment scripts. |
| D33 | AdaFace is exported with a **fixed batch of 1**: CoreML runs it at ~5 ms per face on the M2 versus ~190 ms for a dynamic-batch export (identical outputs, max difference 1e-6 vs PyTorch). |

### 1.2 Changed or added later

| # | Was | Now |
|---|---|---|
| D7, D8, D10 | A private team repo; Ankit writes all code; data on Ankit's machine | This version, SightTrack, is developed and maintained by Ayush Kumar Jha. Data stays on the machine that runs it |
| D16, D21 | "CANDIDATE MATCH — UNVERIFIED", the name SPYDER | The name **SightTrack**. A match is a **sighting**: "Is this Mira Okafor?", answered It's them, Someone else or Not sure. The package and commands keep their old names for now |
| D17 | Framer Motion | Its successor, `motion` |
| D22 | Quick-scan | Called **Quick look**. **Search with a photo** was added: a photo kept only for one search of recorded videos, never armed on the cameras |
| D23 | Evidence kept until the alert is resolved, plus 7 days | Pictures are kept 7 days after "It's them" (1, 7 or 30), 1 day after "Someone else", and 30 days if not answered, after 3 days' notice (§6). Owners can **discard** a sighting |
| D26 | Provisional 0.36 | Still provisional. Calibrating on benchmark data gives about 0.80, far too high for ordinary cameras, so the app keeps 0.36 until it is calibrated on the cameras it uses. The quality gate is 0.0 (off) by default |
| D30 | Description by a PAR model | Only the clothing-colour version was built. No PAR model is used |
| D34 | (new) | **Accounts**: an owner account made on first start, then owner and staff accounts. Staff see and answer sightings, watch cameras, use a quick look and search; everything else is owners only |
| D35 | (new) | **This computer only**: the server listens on 127.0.0.1 and refuses any other address |
| D36 | (new) | **This computer's camera** opens only when an owner turns it on, and turns off a minute after nobody has the app open, unless an owner keeps it watching |
| D37 | (new) | **Encrypted backups**, off until an owner turns them on; the newest 7 are kept |
| D38 | (new) | **Match scores** are shown as a percentage beside the level needed ("71% similar, 36% needed"), with the note that the score is similarity, not certainty |
| D39 | D12 | **Appearances in video search**: a tracker often splits one person passing into many short tracks, so matches in the same video less than 5 s apart are shown as one possible sighting, with its best picture and score and "Show all" for every picture, 60 at a time. Every match is grouped first; then the 20 closest appearances (`top_r`) show, with "Show more" for the rest. Matching and the level don't change |
| D40 | (new) | **Review and History**: the Today page is now called Review, and the Sightings page is called History. Old `/sightings` addresses still open the same sighting, report or filters. Review shows one sighting at a time, with both faces, the full camera picture, the answers and the score, and opens the next one after an answer |
| D41 | D38 | **No match words**: "Strong match", "Fair match" and "Weak match" are gone, because the level is still provisional. The percentage and the level needed stay. The answers read the same everywhere: It's them, Someone else, Not sure |
| D42 | (new) | **Saved photos are cropped around the face** wherever they are compared with a camera's picture. If a photo shows no face, or several, it is shown whole. The crops are kept only in memory, 16 MB at most, never on disk |
| D43 | D39 | **Search leads with a timeline** for each video that has results. Choosing a face shows its time, and choosing a time shows its face. Marks that would overlap join into one with a number, and marks not loaded yet are not filled. When nothing matched there is no timeline |
| D44 | (new) | **Video times** on the Search page are always rounded to the nearest second |

---

## Status (2026-12-25)

| Milestone | Status |
|---|---|
| M0 Foundations | ✅ done |
| M1 Thin slice (enrol → index → scan) | ✅ done |
| M2 Live Watch | ✅ done, with this computer's camera, network cameras and replayed video |
| M3 Data collection | ⏳ no volunteer gallery yet (layout in `spyderweb/evaluation/gallery.py`) |
| M4 Multi-model + degradation | ✅ ArcFace, SFace, AdaFace |
| M5 Calibration + metrics | ✅ built and tested · ⏳ needs the gallery or camera footage |
| M6 API, UI, quick look, descriptions | ✅ done, plus accounts, backups, discard, search with a photo, Review, History and the search timeline |
| M7 Experiments | ✅ E10–E14 run on public benchmarks · ⏳ E1–E9 need M3 · E15 (classroom test) has no data yet |

---

## 2. Operating modes

SightTrack has two modes that share one detection and embedding pipeline.

### 2.1 Live cameras
Sources are this computer's camera, network cameras (RTSP or an HTTP stream) and a recorded
video played as a camera.

```
frame (shown at 25 fps; faces checked at 5 fps)
  → detect faces (SCRFD-10G)
  → track (greedy IoU)                ─ one track per person in view
  → quality gate ── fail ──► drop
  → align + embed (unit vector)
  → compare with the people being looked for (a small matrix product, no FAISS)
      best score ≥ τ ?
        no  → discard the embedding (nothing stored)
        yes → make or update one SIGHTING for (track, person)
              → clothing colours from the body region
              → push over WebSocket → "Is this …?" on Review
              → save the evidence: best face, one frame, scores
              → activity log
```

People are looked for from the saved People list, or from a **quick look** photo.

### 2.2 Recorded video search
The user chooses a saved person or a photo, then one or more recorded videos.

```
recorded video
  → (if not cached) index: detect → track → gate → embed → FAISS IndexFlatIP per (video, model)
  → search the person's template, top R tracks
      best score ≥ τ ?  → ranked results, one per appearance, with timeline markers
      else             → "No match found", with the closest score and the level needed
  → activity log
```

### 2.3 Hard rules (enforced in code and covered by tests)
1. The quality gate runs **before** embedding, so rejected faces are never embedded or stored.
2. Clothing colours are described **only at or above τ**; `describe()` refuses below τ.
3. τ is set **per model** and never compared across models.
4. Every add, quick look, search, answer, discard and settings change is written to the activity
   log, which is append-only.

---

## 3. Architecture

```
┌───────────────────────── frontend/ (React + TS) ─────────────────────────┐
│ Review · History · People · Cameras · Search · Settings (6 sections)      │
└──────────▲ REST ──────────────▲ WebSocket (events) ──────────▲ MJPEG ────┘
           │                    │                              │
┌──────────┴────────────────────┴──── spyderweb.api (FastAPI) ─┴───────────┐
│ routes: accounts, subjects, alerts, live, recordings, backups, system     │
│ runtime: cameras, live watch, searches, clean-up · auth: sessions, roles │
└──────────┬───────────────────────────────────────────────────────────────┘
           │
   ┌───────┴────────┬──────────────┬────────────────┬──────────────┐
   │ sources        │ perception   │ watch          │ retrieval    │
   │ camera/stream/ │ detect·gate· │ watchlist ·    │ FAISS index  │
   │ video          │ embed        │ alerts · hours │ search · τ   │
   └────────────────┴──────────────┴────────────────┴──────────────┘
           │                                   │
   ┌───────┴───────────┐               ┌───────┴──────────────────┐
   │ description       │               │ storage (SQLite) + gc    │
   │ (clothing colours)│               │ backup (encrypted files) │
   └───────────────────┘               └──────────────────────────┘
```

Each live camera runs in its own background thread. Pictures are shown at the display rate, and
recognition runs on a sample of them, so the live view never lags behind.

---

## 4. Repository layout

```
├── documentation/
│   ├── WORKFLOW.md           this file
│   └── screenshots/          README pictures (drawn faces only)
├── src/spyderweb/
│   ├── accounts.py           passwords, sessions, sign-in waits
│   ├── config.py             typed config loaded from configs/*.yaml
│   ├── types.py              shared dataclasses (§5)
│   ├── models.py             model download and checksums
│   ├── sources/              live.py (cameras, streams), video.py, devices.py, addresses.py
│   ├── perception/           engine.py (detect, align, embed), quality.py, recognizers.py
│   ├── tracking/             tracker.py (greedy IoU)
│   ├── enrolment/            template.py, service.py
│   ├── retrieval/            index.py, indexing.py, search.py, threshold.py
│   ├── watch/                watchlist.py, runner.py, alerts.py, evidence.py, hours.py
│   ├── description/          attributes.py (clothing colours)
│   ├── storage/              db.py (SQLite and its numbered upgrades), gc.py, private.py, …
│   ├── backup/               backups.py, format.py (encryption), restore.py
│   ├── evaluation/           metrics, degradation, gallery, protocol, benchmark loaders
│   ├── api/                  app.py, runtime.py, auth.py, annotate.py, face_crops.py, routes/
│   └── cli.py                Typer apps: spyderweb, spydercam
├── frontend/src/             app/, features/ (one folder per page), components/, lib/, state/
├── eval/
│   ├── protocols/            frozen split (once made)
│   ├── experiments/          e1_baseline.py … e15_classroom.py
│   └── results/              CSV + PNG (committed)
├── configs/                  default.yaml, sweeps/
├── scripts/                  export_adaface_onnx.py
├── tests/
├── data/                     gitignored: database, photos, sighting pictures, caches
├── models/                   gitignored: downloaded weights
├── pyproject.toml, uv.lock, Makefile
└── README.md
```

---

## 5. Core data contracts

```python
@dataclass(frozen=True)
class Frame:
    source_id: str
    index: int
    timestamp_s: float
    image: np.ndarray  # BGR uint8


@dataclass(frozen=True)
class FaceObservation:
    source_id: str
    frame_index: int
    timestamp_s: float
    track_id: int
    bbox: tuple[int, int, int, int]
    landmarks: np.ndarray  # (5, 2)
    det_score: float
    interocular_px: float
    quality: float


@dataclass(frozen=True)
class Template:
    template_id: str  # person id or quick look id
    model_name: str
    n_photos: int
    k_views: int
    vector: np.ndarray  # unit norm


@dataclass(frozen=True)
class TrackCandidate:
    source_id: str
    track_id: int
    best_frame_index: int
    best_timestamp_s: float
    score: float  # max cosine over the track's frames
    quality: float
    rank: int


@dataclass(frozen=True)
class SearchResult:
    search_id: str
    template_id: str
    model_name: str
    threshold: float
    target_fpir: float
    candidates: list[TrackCandidate]  # empty ⇒ explicit no match
    faces_searched: int
```

SQLite tables: `subjects`, `subject_photos`, `templates`, `recordings`, `cameras`, `alerts`,
`audit` (append-only), `accounts`, `sessions`, `sign_in_waits`, `numbers`. Each change to the
database is a numbered upgrade step, tested from the version before.

---

## 6. Storage and clean-up

| Data | Kept? | Lifetime |
|---|---|---|
| Live video | **Never stored** | — |
| Live faces that match nobody | No face data or face picture kept, but they can be in a sighting's wide picture | until that sighting's pictures are deleted |
| Recorded videos an owner adds | Yes, with everyone in them | until an owner deletes the video |
| Sighting pictures (best face, one frame) | Yes | 7 days after "It's them" (owners choose 1, 7 or 30); 1 day after "Someone else"; 30 days if not answered or "Not sure", never without 3 days' notice |
| Sighting text | Yes | until an owner discards the sighting |
| Quick look photo | Yes | until it is stopped, unless saved as a person |
| Search-with-a-photo photo | Yes | that search only: deleted on another photo, leaving the page, signing out, after 1 hour, or at start-up |
| People's photos and templates | Yes | until the person is removed |
| Faces cropped from people's photos and quick look photos | In memory only, never on disk | until the photo changes, the person is removed, the quick look ends or the server stops; 16 MB at most, the least used go first |
| Recorded-video FAISS index | Cache | at most 7 days, and at most 2 GB in total |
| Database copies made before an upgrade | Yes | 30 days |
| Activity log | Yes | never deleted (text only, no images) |
| Encrypted backups (if turned on) | Yes | the newest 7 |

The server cleans up at start-up and every 24 hours, and checks for sighting pictures whose time is up
every 10 minutes while it runs; `spyderweb gc` does the clean-up by hand.
The data folder is readable only by the user who runs SightTrack.

---

## 7. Models and tools

| Stage | Used | Notes |
|---|---|---|
| Detection + landmarks | SCRFD-10G (InsightFace `buffalo_l`) | 640 px input, confidence ≥ 0.5 |
| Tracking | Greedy IoU tracker | IoU ≥ 0.3; a track ends after 1 s without a face |
| Quality | Heuristic: detector score, face size, sharpness | gate off (0.0) by default |
| Embedding | **ArcFace R50** (default), SFace (OpenCV Zoo), AdaFace IR-101 (optional ONNX export) | templates per model |
| Index | FAISS `IndexFlatIP` | exact search is enough at this scale (E13) |
| Description | Clothing colours from body regions estimated from the face box | only at or above τ |
| Backend | FastAPI, Uvicorn, Typer, Pydantic, `cryptography` (backups) | |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS 4, React Router, `motion` | |
| Storage | SQLite with plain `sqlite3` | |
| Tooling | uv, Ruff, pytest, oxlint, pre-commit, GitHub Actions CI | |

Licence note: InsightFace pretrained weights are for **non-commercial research use only**, and
every setup uses its detector. The README says so.

---

## 8. Milestones and gates

Milestones were done in order. A gate had to pass before the next milestone started, except
data collection, which runs in parallel.

### M0 — Foundations
- `pyproject.toml` with `uv`, a `.venv`, `ruff`, `pytest`, pre-commit, and a CI workflow (lint + tests).
- `configs/default.yaml` and a typed `config.py`; `types.py` with the §5 contracts.
- Model download with checksums (`spyderweb models download`).
- README quickstart.

**Gate M0:** a fresh clone, then `make setup`, then `uv run spyderweb --help` works.

### M1 — Thin vertical slice (ArcFace only, recorded video, CLI)
- Video → detect → track → gate → embed → FAISS → enrol (1 photo) → search → fixed τ.
- `spyderweb enrol photo.jpg --name "Test A"`, `spyderweb scan video.mp4 --subject SUB-0001`.
- Unit tests for each stage plus one end-to-end test on a short sample clip.

**Gate M1:** finds the person in a recorded clip and returns "no match" for a clip without them.

### M2 — Live watch (CLI)
- This computer's camera and replayed video in real time, in a background worker.
- Watchlist matcher, alert manager (per track, cooldown), evidence storage, activity log, clean-up.
- `spydercam --source mac` prints alerts to the terminal.

**Gate M2:** walking past the camera raises exactly one alert per pass, and nothing is stored for
non-matching faces.

### M3 — Data collection (parallel track)
- Consent signed **before** recording.
- Per volunteer: 1 reference photo + clips at 3 distances (~2, 5, 10 m) × 2 lighting conditions, from a phone mounted ~2.5 m high and angled down.
- Pseudonymous IDs; optional gender and eyewear fields.
- Validation / test split (~30 / 70 by volunteer) frozen in `eval/protocols/split.json`.

**Gate M3:** ≥ 25 volunteers, split frozen, consent forms filed offline.

### M4 — Multi-model, enrolment, degradation
- SFace and AdaFace, each checked on LFW pairs against its published accuracy.
- Augmented enrolment (K ∈ {1, 5, 10, 20}) and an optional multi-photo template.
- Degradation chain (§9.2), deterministic and seeded, configured by YAML.

### M5 — Calibration and metrics
- Non-mated **track-level** searches from validation volunteers withheld from the gallery + TinyFace distractors.
- τ = the `(1 − target FPIR)` quantile of non-mated **track-best** scores, per model and per gate setting.
- FPIR, FNIR, CMC and ERC implemented and unit tested against hand-computed examples.

### M6 — API, frontend, quick look, descriptions
- FastAPI routes, WebSocket events, MJPEG for the live view.
- The frontend wired to the API: Review, History, People, Cameras, Search, Settings.
- Quick look, and the It's them / Someone else / Not sure answers.
- Later: accounts and roles, encrypted backups, discard, search with a photo, match scores, the search timeline.

### M7 — Evaluation and report
- Run the experiments (§9.3) and choose the default model.
- **Delete the volunteer data** at the end and write a dated deletion note.

### Later
- Real CCTV with ONVIF discovery where supported.
- Licensed models before any real use (see the README).
- Never built: web lookup of matched people.

---

## 9. Evaluation protocol

### 9.1 Searches
- **Mated:** each test volunteer's reference photo searched against footage containing them.
- **Non-mated:** templates of people absent from the searched footage (withheld volunteers + TinyFace distractors). Estimating FPIR = 1% needs ≳ 1,000 searches, and 0.1% needs ≳ 10,000.
- All metrics are computed at **track level**.

### 9.2 Degradation sweep (one parameter at a time; the others stay clean)

| Parameter | Levels |
|---|---|
| Interocular distance (px) | 64, 48, 32, 24, 16, 12, 8 |
| Motion blur kernel (px) | 0, 3, 5, 9, 15 |
| Sensor noise σ | 0, 5, 10, 20 |
| JPEG quality | 95, 70, 50, 30, 15 |
| Illumination gain | 1.0, 0.6, 0.4, 0.2 |
| Pose (yaw bins from landmarks) | 0–15°, 15–30°, 30–45°, >45° |

Detection rate is reported **separately** from recognition FNIR, so a missing face isn't counted as a recognition failure.

### 9.3 Experiments

| # | Experiment | Output |
|---|---|---|
| E1 | Clean baseline, 3 models, K=1 | FNIR@FPIR, CMC |
| E2 | Degradation sweep × 3 models | FNIR@FPIR vs each parameter |
| E3 | K ∈ {1, 5, 10, 20} at 2–3 degradation levels | effect of augmented enrolment |
| E3b | 1 photo vs 3 photos | effect of multi-photo enrolment |
| E4 | Quality gate sweep | ERC per model |
| E5 | TinyFace | native vs synthetic degradation |
| E6 | τ from validation applied to test | achieved FPIR vs target FPIR |
| E7 | Subgroups (gender, eyewear) | FPIR / FNIR with group sizes |
| E8 | Throughput | fps for live, time to index 1 h, search latency p50/p95 |
| E9 | Super-resolution before embedding (stretch) | FNIR change **and** FPIR change |
| E10 | QMUL-SurvFace, official protocol | rank-k, TPIR@FPIR, calibration check |
| E11 | LFW with degraded probes | verification accuracy |
| E12 | QMUL-SurvFace, app-like settings | watchlist size, track averaging, fusion |
| E13 | Vector search scaling | recall, latency, memory per index type |
| E14 | SCface, one mugshot vs surveillance cameras | rank-1, open-set TPIR, per distance |
| E15 | One recorded lesson (attendance test) | per seat row, with a page to check each face |

E1–E9 need the volunteer gallery (M3). E10–E14 use public benchmarks; their results are in the
README. Every result CSV header records the git commit, config path and command.

---

## 10. Code standards

- **Readable first.** Small modules, one responsibility each; names over comments; docstrings on public functions; type hints everywhere.
- **One way to run things:** `make setup`, then `uv run spyderweb …`. No ad-hoc scripts in the README.
- **Config, not constants:** thresholds, K, fps, paths and model all come from `configs/*.yaml`.
- **Tests:** unit tests per module, end-to-end tests on short clips, and tests for the hard rules in §2.3, the clean-up, roles and every database upgrade.
- **Lint and format:** `ruff check` + `ruff format` and `oxlint`, enforced by pre-commit and CI.
- **Git:** `main` is the default branch; work happens on branches. Commit subjects are short.
- **Never commit:** `data/`, `models/`, videos, photos, embeddings, databases, backups, consent scans, `.env`.

---

## 11. Ethics and data handling

- [ ] Signed consent before any recording, covering capture, storage, the optional fields and deletion.
- [ ] Data only on the local disk of the machine that runs it, never in cloud sync folders.
- [ ] Pseudonymous IDs for volunteers; the name mapping is kept offline.
- [ ] No real persons of interest; no police databases; no web lookup.
- [ ] The app always asks "Is this …?", shows the score and the level needed, and leaves the answer to a person.
- [ ] No live video is stored; clean-up runs at start-up and every day.
- [ ] Pictures in the README and reports show only drawn faces, or volunteers who agreed to appear.
- [ ] Volunteer data is deleted at the end of the project, with a dated note.

---

## 12. Risks

| Risk | Mitigation |
|---|---|
| Live too slow at 5 fps | One model for live; recognition on a sample of pictures; CoreML |
| Disk fills | Index cache cap + clean-up |
| Few volunteers | Minimum of 25; TinyFace mated identities supplement them |
| Too few non-mated searches for low FPIR | TinyFace distractors; the count is stated next to each FPIR |
| AdaFace / SFace preprocessing mismatch | Checked on LFW before the sweeps |
| Tiny faces not detected | Detection rate reported separately |
| A threshold from benchmark data used on real cameras | The app keeps the provisional level until calibrated on its own cameras |
