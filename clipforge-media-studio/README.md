# ClipForge Media Studio

A self-hosted web app for multitrack audio editing, mixing, trimming, and converting MP4, WebM, and MP3 files. FastAPI serves the dark-mode timeline interface and queues FFmpeg work; uploaded and rendered media are written under `/tmp/clipforge`. Job state is held in memory, so this single-process app is intended for a local or small self-hosted instance rather than a multi-worker deployment.

## Features

- Upload MP4, WebM, or MP3 files up to 250 MB.
- Arrange up to 12 audio tracks on a waveform timeline; drag tracks to set their mix position, adjust per-track and master volume, mute or solo.
- Preview the synchronized mix in-browser with seek, playback speed, and voice-clarity or warmth effects.
- Mix and export to MP3, WAV, or audio-only WebM; optionally apply FFmpeg noise reduction and trim the mix.
- Export video as MP4 (H.264/AAC) or WebM (VP9/Opus), or extract audio as MP3.
- Keep original video dimensions or scale to 1080p, 720p, or 480p.
- Trim using seconds or `HH:MM:SS`; choose an end timestamp or a duration.
- Poll job status and progress and download completed exports.

## Run locally

Python 3.12 and FFmpeg (including `ffprobe`) must be available on `PATH`.

```powershell
cd clipforge-media-studio
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000>. The health endpoint is <http://127.0.0.1:8000/health>.

## Docker

Build and run the container:

```powershell
docker build -t clipforge-media-studio:v1 .
docker run --rm -p 8000:8000 clipforge-media-studio:v1
```

Open <http://localhost:8000>. To persist media during container operation, mount a writable volume at `/tmp/clipforge`.

## API

- `GET /` — studio UI
- `GET /health` — application and FFmpeg availability
- `POST /api/jobs` — multipart fields: `file`, `output_format` (`mp4`, `webm`, `mp3`), optional `resolution` (`original`, `1080p`, `720p`, `480p`), optional `start_time`, optional `end_time`, and `end_mode` (`end` or `duration`)
- `POST /api/jobs/mix` — multipart fields: repeated `files` (up to 12), `track_settings` (JSON array of `{offset, volume}` objects), `output_format` (`mp3`, `wav`, `webm`), optional `start_time`, `end_time`, and `end_mode`, `noise_reduction` (`true`/`false`), and `effect` (`none`, `voice`, `warm`)
- `GET /api/jobs/{job_id}` — status, progress, output filename and size
- `GET /api/jobs/{job_id}/download` — completed export

The end-time mode interprets the value as a timestamp from the start of the source; when a start is provided, the app calculates the clip length. Duration mode interprets it as a length measured from the selected start.

## FFmpeg behavior

FFmpeg is launched with argument arrays (not through a shell) and emits machine-readable progress using `-progress pipe:1 -nostats`. The app probes duration with `ffprobe` to calculate percentage progress. A provided start is passed as `-ss` before the input; the calculated clip length is passed as `-t`. Video resizing uses `-vf scale=-2:<height>` to preserve aspect ratio and use an even output width.

- MP4: `-c:v libx264 -preset medium -crf 23 -c:a aac -movflags +faststart`
- WebM: `-c:v libvpx-vp9 -crf 32 -b:v 0 -c:a libopus`
- MP3: `-vn -c:a libmp3lame -q:a 2`
- Mix jobs normalize each input to stereo 44.1 kHz, apply track volume/offset using `volume` and `adelay`, then combine tracks with `amix`. Optional noise reduction uses `afftdn`; voice clarity and warmth apply high-pass/equalizer filters.

Jobs are processed asynchronously by FastAPI background tasks. Browser preview decodes the uploaded media locally; exports are rendered by FFmpeg on the server. Status is process-local and resets on restart; use a single Uvicorn worker because the in-memory job registry is not shared across workers.
