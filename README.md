# ClipForge Media Studio

<div align="center">

**A self-hosted multitrack media editor powered by FastAPI and FFmpeg**

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![FFmpeg](https://img.shields.io/badge/FFmpeg-Media%20Engine-007808?logo=ffmpeg&logoColor=white)](https://ffmpeg.org/)
[![Docker](https://img.shields.io/badge/Docker-Ready-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)
[![Azure](https://img.shields.io/badge/Azure-AKS-0078D4?logo=microsoftazure&logoColor=white)](https://azure.microsoft.com/products/kubernetes-service)

</div>

ClipForge is a browser-based audio and video editing studio. It provides a dark multitrack timeline, local waveform playback, track offsets and volume controls, audio effects, trim settings, and server-side FFmpeg exports.

The application is suitable for local development and demonstrations. The in-memory job implementation is intentionally lightweight and should be read with the [production considerations](#production-considerations) below before deploying at scale.

---

## Table of contents

- [Screenshots](#screenshots)
- [Architecture](#architecture)
- [Features](#features)
- [Technology stack](#technology-stack)
- [Getting started](#getting-started)
- [Docker](#docker)
- [Azure Kubernetes Service deployment](#azure-kubernetes-service-deployment)
- [Using the editor](#using-the-editor)
- [API reference](#api-reference)
- [FFmpeg processing](#ffmpeg-processing)
- [Project structure](#project-structure)
- [Production considerations](#production-considerations)
- [Troubleshooting](#troubleshooting)

---

## Screenshots

### Multitrack media workspace

![ClipForge multitrack editor](docs/Screenshot%202026-12-10%20113443.png)

The timeline supports up to 12 tracks, per-track mute and solo controls, master volume, track offsets, playback speed, noise reduction, voice or warmth effects, and export trimming.

### Media editing and single-file conversion

![ClipForge audio and conversion tools](docs/Screenshot%202026-12-10%20112542.png)

The sidebar provides export formats, trimming modes, recent job progress, and a quick single-file converter.

### Azure AKS monitoring

![Azure Container Insights and AKS monitoring](docs/aks-container-insights-monitoring.png)

Azure Container Insights provides AKS workload visibility, pod and controller log counts, cluster networking metrics, and load balancer monitoring for the ClipForge deployment.

---

## Architecture

### Application architecture

```mermaid
flowchart LR
    User([Browser]) -->|HTTP/HTTPS| LB[Azure Load Balancer]
    LB --> Ingress[NGINX Ingress Controller]
    Ingress --> Service[ClusterIP Service :8000]
    Service --> Pod1[FastAPI Pod]
    Service --> Pod2[FastAPI Pod]
    Pod1 --> FFmpeg1[FFmpeg / ffprobe]
    Pod2 --> FFmpeg2[FFmpeg / ffprobe]
    Pod1 --> Storage1["Ephemeral storage<br/>/tmp/clipforge"]
    Pod2 --> Storage2["Ephemeral storage<br/>/tmp/clipforge"]
```

The repository also includes a production deployment diagram:

![ClipForge Azure AKS architecture](docs/arch.png)

### Request flow

1. The browser uploads a media file or up to 12 audio/video tracks.
2. FastAPI validates the file type, time values, track settings, and upload size.
3. Media is written to `/tmp/clipforge/uploads/<job-id>`.
4. FastAPI schedules the render through a FastAPI background task.
5. FFmpeg or FFprobe performs trimming, conversion, scaling, mixing, filtering, or encoding.
6. The rendered file is written to `/tmp/clipforge/outputs/<job-id>`.
7. The browser polls job status and downloads the completed output.

---

## Features

### Timeline editor

- Add, remove, mute, and solo up to 12 tracks.
- Drag clips along a timeline to set their start offsets.
- Adjust individual track volume and the master volume.
- Preview media locally in the browser.
- Seek, skip by five seconds, change playback speed, and inspect the full-project overview.
- Select a track and apply export settings to the complete mix.

### Multitrack mixing

- Combine MP4, WebM, or MP3 sources into an audio mix.
- Output MP3, WAV, or WebM with Opus audio.
- Apply per-track volume and millisecond offsets.
- Apply light FFT noise reduction.
- Choose no effect, voice clarity, or warmth.
- Trim the final mix by absolute end timestamp or duration.

### Single-file conversion

- Convert MP4, WebM, or MP3 sources.
- Export MP4 with H.264/AAC.
- Export WebM with VP9/Opus.
- Extract audio directly as MP3.
- Preserve the original resolution or scale to 1080p, 720p, or 480p.
- Trim using seconds or `HH:MM:SS`.

### Service capabilities

- 250 MB individual upload limit for single-file jobs.
- 250 MB combined limit for multitrack uploads.
- Machine-readable FFmpeg progress reporting.
- Live status and percentage updates.
- Readiness and liveness health checks.
- Non-root container execution.

---

## Technology stack

| Area | Technology |
|---|---|
| Backend | Python 3.12, FastAPI |
| ASGI server | Uvicorn |
| Media processing | FFmpeg, ffprobe |
| Browser editor | HTML, CSS, JavaScript, Web Audio API |
| Containerization | Docker |
| Kubernetes | Azure Kubernetes Service |
| Ingress | NGINX Ingress Controller |
| Registry example | Azure Container Registry |
| Monitoring example | Azure Monitor, Container Insights, Prometheus |

---

## Getting started

### Prerequisites

- Python 3.12
- FFmpeg and `ffprobe` available on `PATH`
- A modern Chromium, Firefox, or Edge browser
- Docker, if using the container workflow

### Run locally on Windows

```powershell
cd clipforge-media-studio

python -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
pip install -r requirements.txt

uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open:

- Application: http://127.0.0.1:8000
- API documentation: http://127.0.0.1:8000/docs
- Health check: http://127.0.0.1:8000/health

Verify FFmpeg and FFprobe:

```powershell
ffmpeg -version
ffprobe -version
```

### Run on Linux or macOS

```bash
cd clipforge-media-studio
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

---

## Docker

### Build and run

```powershell
cd clipforge-media-studio

docker build -t clipforge-media-studio:v1 .
docker run --rm -p 8000:8000 clipforge-media-studio:v1
```

Open http://localhost:8000.

### Persist generated media

```powershell
docker run --rm `
  -p 8000:8000 `
  -v clipforge-data:/tmp/clipforge `
  clipforge-media-studio:v1
```

The container:

- Uses Python 3.12 slim.
- Installs FFmpeg.
- Creates `/tmp/clipforge/uploads` and `/tmp/clipforge/outputs`.
- Runs as a non-root `appuser`.
- Exposes port `8000`.

---

## Azure Kubernetes Service deployment

The [`infra/main.yaml`](infra/main.yaml) manifest creates the `technova` namespace, a two-replica deployment, and a ClusterIP service. [`infra/ingress.yaml`](infra/ingress.yaml) exposes the service through NGINX at:

http://clipforge-tn-lab.centralindia.cloudapp.azure.com

### Example deployment

Build and push the image to Azure Container Registry:

```powershell
az acr build `
  --registry <registry-name> `
  --image clipforge-media-studio:v1 `
  ./clipforge-media-studio
```

Update `infra/main.yaml` if your ACR name or image tag differs:

```yaml
image: <registry-name>.azurecr.io/clipforge-media-studio:v1
```

Apply the manifests:

```powershell
kubectl apply -f clipforge-media-studio/infra/main.yaml
kubectl apply -f clipforge-media-studio/infra/ingress.yaml
```

Verify the deployment:

```powershell
kubectl get deployments,pods,svc,ingress -n technova
kubectl rollout status deployment/clipforge-media-studio -n technova
kubectl get ingress clipforge-ingress -n technova
```

Check application health:

```powershell
kubectl exec -n technova deployment/clipforge-media-studio -- `
  python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/health').read())"
```

View logs:

```powershell
kubectl logs -n technova deployment/clipforge-media-studio --tail=100
```

### Manifest behavior

| Setting | Value |
|---|---|
| Namespace | `technova` |
| Replicas | `2` |
| Container port | `8000` |
| Service | ClusterIP on port `8000` |
| Readiness probe | `GET /health` |
| Liveness probe | `GET /health` |
| Request memory | `256 Mi` |
| Request CPU | `250m` |
| Memory limit | `1 Gi` |
| CPU limit | `1000m` |
| Maximum ingress upload | `250m` |
| Ingress read/send timeout | `300` seconds |

---

## Using the editor

1. Open the ClipForge workspace.
2. Select **Add tracks** and choose MP4, WebM, or MP3 files.
3. Use the drag handle or mute/solo controls for each track.
4. Drag a clip horizontally to change its timeline offset.
5. Adjust the selected track and master volume.
6. Enable noise reduction or select a voice/warmth effect.
7. Choose MP3, WAV, or WebM as the mix format.
8. Optionally enter a start and end time or duration.
9. Select **Export mix**.
10. Watch the progress under **Recent exports**, then download the result.

Time fields accept either:

- Seconds, for example `90`
- `HH:MM:SS`, for example `00:01:30`

When `End timestamp` is selected, the end value is interpreted from the beginning of the source. When `Duration from start` is selected, the end field is interpreted as the clip length after the start point.

---

## API reference

Interactive Swagger documentation is available at `/docs`.

### Health

```http
GET /health
```

Response:

```json
{
  "status": "healthy",
  "ffmpeg": true
}
```

### Convert one file

```http
POST /api/jobs
Content-Type: multipart/form-data
```

| Field | Required | Values |
|---|---:|---|
| `file` | Yes | MP4, WebM, or MP3 |
| `output_format` | Yes | `mp4`, `webm`, `mp3` |
| `resolution` | No | `original`, `1080p`, `720p`, `480p` |
| `start_time` | No | Seconds or `HH:MM:SS` |
| `end_time` | No | Seconds or `HH:MM:SS` |
| `end_mode` | No | `end` or `duration` |

### Mix tracks

```http
POST /api/jobs/mix
Content-Type: multipart/form-data
```

| Field | Required | Values |
|---|---:|---|
| `files` | Yes | 1–12 MP4, WebM, or MP3 files |
| `track_settings` | Yes | JSON offset/volume objects |
| `output_format` | No | `mp3`, `wav`, `webm` |
| `start_time` | No | Seconds or `HH:MM:SS` |
| `end_time` | No | Seconds or `HH:MM:SS` |
| `end_mode` | No | `end` or `duration` |
| `noise_reduction` | No | `true` or `false` |
| `effect` | No | `none`, `voice`, `warm` |

Example track settings:

```json
[
  {"offset": 0, "volume": 1},
  {"offset": 3.5, "volume": 0.8},
  {"offset": 8, "volume": 1.2}
]
```

### Get job status

```http
GET /api/jobs/{job_id}
```

Example response:

```json
{
  "id": "1c8c4e5a-8b18-4ef1-ae5c-a6eb130af4ef",
  "status": "Processing",
  "progress": 42,
  "output_filename": "clipforge-mix-1c8c4e5a.mp3",
  "output_size": null,
  "error": null
}
```

Status values are `Queued`, `Processing`, `Completed`, or `Failed`.

### Download an export

```http
GET /api/jobs/{job_id}/download
```

The endpoint returns HTTP `409 Conflict` if the export is not complete.

---

## FFmpeg processing

FFmpeg commands are built with argument arrays rather than a shell. Progress is read from the `-progress pipe:1 -nostats` interface and source duration is discovered with `ffprobe`.

| Output | Encoding |
|---|---|
| MP4 | H.264 video, AAC audio, medium preset, CRF 23, faststart |
| WebM | VP9 video, Opus audio |
| MP3 | MP3 LAME audio at quality level 2 |
| WAV | PCM signed 16-bit little-endian |
| Opus WebM | Opus audio at 160 kbps |

Video scaling uses:

```text
scale=-2:<height>
```

This preserves aspect ratio and keeps an even output width.

Mix processing:

- Resamples every track to 44.1 kHz stereo.
- Applies `aresample`, `aformat`, and `asetpts` for consistent timing.
- Applies track `volume`.
- Applies track offsets with `adelay`.
- Combines tracks with `amix` and longest-track duration.
- Optionally applies `afftdn`, high-pass/equalizer voice filters, or warmth equalization.
- Applies final trim filters when requested.

---

## Project structure

```text
clipforge-media-studio/
├── app/
│   ├── __init__.py
│   ├── main.py                 # FastAPI routes and FFmpeg jobs
│   └── static/
│       └── index.html          # Browser-based editor
├── docs/
│   ├── arch.png                # Azure AKS architecture diagram
│   ├── aks-container-insights-monitoring.png
│   ├── Screenshot 2026-12-10 112542.png
│   └── Screenshot 2026-12-10 113443.png
├── infra/
│   ├── main.yaml               # Namespace, deployment, and service
│   └── ingress.yaml            # NGINX ingress
├── Dockerfile
├── requirements.txt
└── README.md
```

---

## Production considerations

This repository is designed as a clear, deployable media studio demonstration rather than a fully distributed production worker platform.

### Stateful job handling

Jobs and export status are stored in a Python dictionary in each process. Status and downloads will fail or disappear after a pod restart and are not shared across pods or Uvicorn workers.

For multiple replicas or workers, add:

- A shared job database or cache.
- A durable object or shared volume for uploads and outputs.
- A message queue and separate worker processes.
- Sticky routing or session affinity if job state remains pod-local.

Keep the deployment at one replica or one Uvicorn worker until shared state is introduced.

### Storage

Media is stored under `/tmp/clipforge`, which is pod-local and ephemeral. Use persistent storage or object storage if files must survive pod rescheduling or container restart.

### Resource sizing

FFmpeg rendering can be CPU and memory intensive. Tune:

- Kubernetes CPU and memory requests and limits.
- Node pool capacity and autoscaling.
- Pod concurrency.
- Upload and proxy timeout limits.
- Persistent volume throughput.

### Security

For internet-facing deployments:

- Enforce HTTPS at the ingress or load balancer.
- Use authentication and authorization.
- Configure object-level and path-level access controls.
- Add upload malware scanning where required.
- Restrict source and output retention.
- Add rate limits and total storage limits.
- Use network policies and pod security settings.

The repository does not currently include authentication or authorization.

---

## Troubleshooting

### The health endpoint reports FFmpeg unavailable

Install FFmpeg and ensure `ffmpeg` and `ffprobe` are on `PATH`.

```powershell
where.exe ffmpeg
where.exe ffprobe
```

### Docker build cannot find FFmpeg

The container installs FFmpeg with `apt-get`. Rebuild with no cache if necessary:

```powershell
docker build --no-cache -t clipforge-media-studio:v1 .
```

### An upload is rejected

Check that:

- The file extension is `.mp4`, `.webm`, or `.mp3`.
- Single-file uploads are 250 MB or smaller.
- Combined track uploads are 250 MB or smaller.
- The mix contains no more than 12 tracks.

### Ingress upload fails

Confirm the NGINX ingress annotation and service route:

```powershell
kubectl describe ingress clipforge-ingress -n technova
kubectl get svc clipforge-media-studio -n technova
```

### Pod health checks fail

Check pod events and logs:

```powershell
kubectl describe pod -n technova -l app=clipforge-media-studio
kubectl logs -n technova -l app=clipforge-media-studio --tail=100
```
