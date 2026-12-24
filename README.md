# SightTrack

SightTrack watches your cameras for people you've added, from one photo of each, and searches
recorded videos for them. When a face looks like someone you added, it makes a **sighting**:
"Is this Mira Okafor?" A person always answers. SightTrack never decides on its own who someone
is.

> **Not ready for real use yet.** Use it only to look for people who have agreed to it. The face
> models it uses are for **non-commercial research only**. No licence is given for reuse of this
> code yet.

<p align="center">
  <img src="documentation/screenshots/today.png" alt="The Review page: the list of sightings to check, the saved photo beside the face the camera saw, the full camera picture, the answers It's them, Someone else and Not sure, and a 71% match score" width="720">
</p>

| | |
|---|---|
| <img src="documentation/screenshots/cameras.png" alt="A camera picture of four drawn people; the matching face has the label “Mira Okafor? 71%”, the others only a number" width="420"> | <img src="documentation/screenshots/today-phone.png" alt="The Review page on a phone" width="200"> |
| <img src="documentation/screenshots/sighting.png" alt="The History page: one row of filters, a list of sightings with their answers and scores, and the open sighting" width="420"> | Every face in these pictures is drawn. |

## Features

- **Accounts.** The first person to open SightTrack creates the **owner** account. Owners add
  other accounts, as **owner** or **staff**. Staff can see and answer sightings, watch the
  cameras, use a quick look, and search videos. Everything else is for owners only: people,
  cameras, recorded videos, settings, accounts, backups, the activity log and discarding
  sightings.
- **People from one photo.** Add a person from one clear photo, once you've recorded that they
  agreed. More photos can be added later.
- **Sightings to check.** One sighting each time someone passes a camera, not one per frame.
  Answer **It's them**, **Someone else** or **Not sure**, undo an answer, or print a sighting as
  a PDF report. Owners can **discard** sightings: the pictures are deleted first, and a sighting
  whose pictures can't be deleted is kept as it was.
- **Match scores.** Each sighting shows how similar the two faces are as a percentage, beside
  the level needed today: "71% similar, 36% needed". This is how similar the two faces are, not
  how sure the app is that it's the same person.
- **Live cameras.** This computer's camera, network cameras (for example RTSP), or a recorded
  video played as a camera. In the live picture a matching face is labelled "Mira Okafor? 71%".
  Other faces get only a number.
- **Search recorded videos** for a saved person, or **with a photo** that is used only for that
  search. A timeline shows where in each video the possible sightings are: choose a face to see
  its time, or a time to see its face.
- **Quick look.** The cameras look for someone from one photo, without adding them to People.
- **Encrypted backups**, once an owner turns them on. **Activity log** of who did what.
- **Review.** What's left to check, one sighting after another, and a day line for each person
  seen today.
- **History.** Every sighting, found by name, camera, date and whether it was answered.

## Setup

You need macOS or Linux, [uv](https://docs.astral.sh/uv/), Node.js 20.19 or newer, `git` and
`make`. uv installs the right Python by itself.

```bash
git clone https://github.com/Ayushjha49/SightTrack.git sighttrack
cd sighttrack
make setup                          # Python packages, frontend packages, git hooks
uv run spyderweb models download    # the face models: about 320 MB to download, 230 MB kept, checked against SHA-256 hashes
```

Then start SightTrack, with the two commands in two terminals:

```bash
make backend                        # the server, on http://127.0.0.1:8000
make frontend                       # the app, on http://localhost:5173
```

Open http://localhost:5173. The first time, it asks you to create the owner account.

Defaults are in `configs/default.yaml`. Put your own changes in `configs/local.yaml`, which git
ignores.

## How to use it

1. **Add a person.** Choose **Add a person**, give one clear photo of their face, and confirm
   they agreed.
2. **Add a camera.** In **Cameras**, choose **Add a camera**: this computer's camera, a network
   camera's address, or a recorded video.
3. **Check sightings.** When someone you added passes a camera, a sighting appears on **Review**.
   Compare the saved photo with the face the camera saw, then answer. The next one opens by
   itself. Find older ones in **History**.
4. **Search videos.** In **Search**, choose a saved person or a photo, choose the videos, then
   press **Search**. **Change search** starts another one. Owners add videos there.
5. **Settings.** Alerts, matching, how long pictures are kept, backups, the people who can sign
   in, and the activity log.

| Command | What it does |
|---|---|
| `uv run spyderweb accounts reset-password NAME` | Set a new password for a forgotten one, on this computer |
| `uv run spyderweb backups restore FILE` | Restore a backup (stop SightTrack first) |
| `uv run spyderweb gc` | Clean up expired pictures now (the server also does this every day) |
| `uv run spyderweb --help` | Every other command |
| `make test` / `make lint` | Tests, and lint for the server and the app |

## Measured results

All numbers come from the CSV files in [`eval/results/`](eval/results/), made by
`eval/experiments/e10`–`e14`. Each CSV header records the git commit, command and config.
"Rank-1" is closed-set identification. "TPIR @ FPIR x" is the share of enrolled people found at
rank 1 when the threshold allows a false-alarm rate x on strangers. ArcFace R50 is the model
SightTrack uses by default.

### SCface: one mugshot vs real surveillance cameras (E14)

130 subjects with one high-resolution frontal mugshot each. Probes come from real surveillance
cameras at three distances. The rows below use the full pipeline (its own detector and
alignment).

| Probes | ArcFace R50 | AdaFace IR-101 | SFace |
|---|---|---|---|
| Visible, 4.2 m (~12 px between the eyes): rank-1 | 86.2% | 89.7% | 53.4% |
| Visible, 2.6 m: rank-1 | 99.5% | 100% | 96.2% |
| Visible, 1.0 m: rank-1 | 100% | 100% | 99.7% |
| Visible, all distances: rank-1 | 95.2% | 96.6% | 83.1% |
| Infrared (night mode), all distances: rank-1 | 74.1% | 76.2% | 46.5% |
| Visible, 4.2 m: TPIR @ FPIR 1% (open set, 10 random halves) | 61.6% | 63.6% | 21.0% |

The detector found a face in 100% of visible probes and 99.5% of infrared probes.

### LFW: clean enrolment photo vs degraded probe (E11)

Standard LFW protocol (6,000 pairs, 10 folds; 5,958 pairs used). Only the probe image is
degraded, which mirrors one-photo enrolment.

| Probe condition | ArcFace R50 | AdaFace IR-101 | SFace |
|---|---|---|---|
| Clean | 99.82% | 99.80% | 99.55% |
| 8 px between the eyes | 99.58% | 99.70% | 98.69% |
| Motion blur (kernel 15) | 98.77% | 99.34% | 97.21% |
| CCTV-like chain (16 px) | 99.66% | 99.60% | 98.69% |

Verification accuracy stays high, but the mean similarity of the same person falls (ArcFace:
0.67 clean, 0.52 at 8 px). That narrows the margin a fixed threshold depends on.

### QMUL-SurvFace: native surveillance faces (E10, E12). This is the weak result.

QMUL-SurvFace holds real, very low-resolution surveillance faces. With the official open-set
protocol (3,000 enrolled identities, each probe image searched on its own), **all three models
perform poorly**:

| Metric | ArcFace R50 | AdaFace IR-101 | SFace |
|---|---|---|---|
| Rank-1 | 10.9% | 10.4% | 4.9% |
| Rank-20 | 28.9% | 26.0% | 19.7% |
| TPIR20 @ FPIR 30% (official metric) | 6.3% | 5.5% | 5.0% |
| TPIR20 @ FPIR 10% | 2.1% | 1.4% | 1.9% |

Calibration still works: thresholds set on validation identities for a 1% false-alarm target
gave 1.8% (ArcFace), 1.1% (AdaFace) and 1.7% (SFace) on test identities. At that threshold,
though, almost every mated probe is missed (FNIR at rank 1 ≥ 99.6%).

E12 measures the same data under conditions closer to how the app is used (ArcFace R50):

| Setting | Rank-1 | TPIR @ FPIR 1% |
|---|---|---|
| Official: 3,000 identities, single image | 10.9% | 0.15% |
| Watchlist of 10, one enrolment photo | 34.6% | 1.1% |
| Watchlist of 100, single image per track | 28.9% | 1.15% |
| Watchlist of 100, 20 images averaged per track | 47.9% | 2.9% |

A smaller watchlist and averaging over a track help, and fusing all three models raises rank-1
only slightly (11.4% vs 10.9% at 3,000 identities). On surveillance faces of this quality,
SightTrack can't give reliable identifications. At best it can shortlist candidates for a
person to check.

### Vector search scaling (E13)

The database is the real ArcFace embeddings of QMUL-SurvFace test images, searched one query at
a time as the app does. SightTrack uses the exact Flat index.

| Database size | Index | Recall@10 | Median query | Memory |
|---|---|---|---|---|
| 10,000 | Flat (exact, used by SightTrack) | 100% | 0.42 ms | 20.5 MB |
| 241,453 | Flat (exact, used by SightTrack) | 100% | 12.2 ms | 494.5 MB |
| 241,453 | HNSW32, ef=128 | 98.5% | 0.65 ms | 560.2 MB |
| 241,453 | IVF1965-PQ64, nprobe=64 | 63.2% | 0.36 ms | 21.9 MB |

Exact search stays at about 12 ms with a quarter of a million faces.

### Reproducing

E10–E14 need the public datasets under `data/benchmarks/` (see each script's docstring). Run
E10 first, because it caches the SurvFace embeddings that E12 and E13 use.

```bash
uv run --group eval python eval/experiments/e14_scface.py
```

> **Don't use `e10_survface.py --apply` for normal cameras.** At 1% false alarms it sets a
> threshold of about 0.80, from tiny (~24 px) unaligned faces searched against 3,000
> identities. With ordinary camera footage the app could then miss most real matches.

E1–E9 need a consented volunteer gallery in `data/gallery/` and a frozen split. Their results
are not included. `eval/experiments/e15_classroom.py` tests one recorded lesson for a possible
attendance mode. It has no results yet.

## Limits

- **Leads, not identifications.** On real low-resolution surveillance faces (QMUL-SurvFace),
  rank-1 accuracy is about 11%. Results only look strong on SCface and LFW, where faces are
  larger or the damage is made up.
- **Distance and night.** At 4.2 m and in infrared night mode, accuracy drops sharply.
- **The match level is provisional.** 36% is a starting value, not one measured on your
  cameras. The face quality score is a simple formula, and the quality gate is off by default.
- **This computer only.** The server listens only on this computer (127.0.0.1) and refuses
  any other address. Using SightTrack from other devices isn't supported yet.
- **Face data isn't encrypted on disk.** Photos, face data and sighting pictures sit in the
  data folder, readable only by your user account. Only backups are encrypted.
- **Some things are kept.** The text of a sighting stays after its pictures are deleted, until
  an owner discards it. The activity log is never deleted.
- **Fairness hasn't been measured** on a volunteer group (E7 needs the gallery).

## Privacy

- **The cameras.** This computer's camera starts only when an owner turns it on. It turns off
  again a minute after nobody has SightTrack open, unless an owner chooses to keep it watching.
  Live video is never recorded. For people who match nobody, no face data and no separate face
  picture is kept. But each sighting also saves a wide picture of the scene, so other people
  nearby can be in it until its pictures are deleted. A video an owner adds holds everyone in
  it, until the owner deletes it.
- **How long sighting pictures are kept**, then deleted by an automatic check when the server
  starts and every 10 minutes while it runs:
  - "It's them": 7 days after the answer. Owners can choose 1, 7 or 30 days.
  - "Someone else": 1 day after the answer.
  - Not answered, or "Not sure": 30 days after the sighting, and never without 3 days' notice
    on the sighting.
- **Faces cropped from saved photos**, shown beside what a camera saw, are kept only in memory,
  never on disk.
- **Search with a photo.** The photo is kept only for that search. It is deleted when you choose
  another photo, leave the page, sign out, after an hour, or when the server starts. It is never
  added to People, and the cameras never look for it. The activity log notes the search without
  the photo or a name.
- **Recorded video search** keeps the face data of everyone in a searched video for a while, to
  make the next search faster. It's removed after 7 days, or sooner when it passes 2 GB.
- **Network camera addresses**, which often hold a login, are kept in their own private file,
  never in the database, the activity log or the page.
- **Accounts.** Passwords are at least 10 characters and stored as scrypt hashes. A session ends
  after 12 hours without use, and after 7 days whatever happens. After 5 wrong passwords, each
  try has to wait, up to 5 minutes.
- **Backups** are off until an owner turns them on with a folder and a password. Then one is made
  every day, plus any made with "Back up now", and the newest 7 are kept. Each file is encrypted
  (AES-256-GCM, with the key behind the password through scrypt). The password is never saved.
  Backups hold the database, people's photos, sighting pictures, camera addresses and settings,
  but not recorded videos. Something deleted stays in older backups until 7 newer ones have been
  made.
- `data/`, `models/`, videos, backups and photos are never committed (see `.gitignore`).

## Models and licences

- **InsightFace `buffalo_l`** (SCRFD detector and ArcFace R50): non-commercial research use only.
  Every setup uses this detector, so **SightTrack as it is now is for non-commercial research
  only.**
- **SFace** (OpenCV Zoo): Apache-2.0. **AdaFace IR-101**: MIT. AdaFace is optional, and is
  exported once with `scripts/export_adaface_onnx.py`.
- **This code:** no licence is given for reuse yet, so all rights are reserved for now.

Design decisions and history: [`documentation/WORKFLOW.md`](documentation/WORKFLOW.md).

---

Based on SPYDER, a team project by Aman Dhaubanjar, Ankit Pokhrel and Ayush Kumar Jha. This version is developed and maintained by Ayush Kumar Jha.
