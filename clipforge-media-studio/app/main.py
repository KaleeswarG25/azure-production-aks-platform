from __future__ import annotations

import asyncio
import json
import math
import re
import shutil
import uuid
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles


BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = Path("/tmp/clipforge")
UPLOAD_DIR = DATA_DIR / "uploads"
OUTPUT_DIR = DATA_DIR / "outputs"
MAX_UPLOAD_BYTES = 250 * 1024 * 1024
ALLOWED_INPUTS = {".mp4", ".webm", ".mp3"}
ALLOWED_OUTPUTS = {"mp4", "webm", "mp3"}
RESOLUTIONS = {"original": None, "1080p": 1080, "720p": 720, "480p": 480}
MIX_OUTPUTS = {"mp3", "wav", "webm"}

app = FastAPI(title="ClipForge Media Studio")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
jobs: dict[str, dict[str, Any]] = {}


@app.get("/", response_class=HTMLResponse)
async def home() -> HTMLResponse:
    return HTMLResponse((STATIC_DIR / "index.html").read_text(encoding="utf-8"))


@app.get("/health")
async def health() -> dict[str, Any]:
    ffmpeg_available = shutil.which("ffmpeg") is not None
    return {
        "status": "healthy" if ffmpeg_available else "unhealthy",
        "ffmpeg": ffmpeg_available,
    }


def parse_time(value: str | None, field_name: str) -> float | None:
    if value is None or not value.strip():
        return None

    text = value.strip()
    try:
        if ":" in text:
            parts = text.split(":")
            if len(parts) != 3 or not re.fullmatch(r"\d{1,2}:\d{2}:\d{2}(?:\.\d+)?", text):
                raise ValueError
            hours, minutes, seconds = parts
            if int(minutes) >= 60 or float(seconds) >= 60:
                raise ValueError
            result = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
        else:
            result = float(text)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"{field_name} must be seconds or HH:MM:SS.",
        ) from exc

    if not math.isfinite(result) or result < 0:
        raise HTTPException(status_code=422, detail=f"{field_name} must be a non-negative time.")
    return result


@app.post("/api/jobs", status_code=202)
async def create_job(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    output_format: str = Form(...),
    resolution: str = Form("original"),
    start_time: str | None = Form(None),
    end_time: str | None = Form(None),
    end_mode: str = Form("end"),
) -> dict[str, Any]:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_INPUTS:
        raise HTTPException(status_code=415, detail="Choose an .mp4, .webm, or .mp3 file.")
    if output_format not in ALLOWED_OUTPUTS:
        raise HTTPException(status_code=422, detail="Output format must be mp4, webm, or mp3.")
    if resolution not in RESOLUTIONS:
        raise HTTPException(status_code=422, detail="Choose original, 1080p, 720p, or 480p.")
    if end_mode not in {"end", "duration"}:
        raise HTTPException(status_code=422, detail="End mode must be end or duration.")

    start = parse_time(start_time, "Start time")
    end = parse_time(end_time, "End time / duration")
    if end is not None and end_mode == "end" and start is not None and end <= start:
        raise HTTPException(status_code=422, detail="End time must be later than start time.")
    if output_format == "mp3":
        resolution = "original"

    job_id = str(uuid.uuid4())
    job_upload_dir = UPLOAD_DIR / job_id
    job_output_dir = OUTPUT_DIR / job_id
    job_upload_dir.mkdir(parents=True, exist_ok=True)
    job_output_dir.mkdir(parents=True, exist_ok=True)
    input_path = job_upload_dir / f"source{suffix}"

    size = 0
    try:
        with input_path.open("wb") as destination:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="Upload exceeds the 250 MB limit.")
                destination.write(chunk)
    except Exception:
        shutil.rmtree(job_upload_dir, ignore_errors=True)
        shutil.rmtree(job_output_dir, ignore_errors=True)
        raise
    finally:
        await file.close()

    if size == 0:
        shutil.rmtree(job_upload_dir, ignore_errors=True)
        shutil.rmtree(job_output_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")

    original_name = Path(file.filename or "media").stem
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "-", original_name).strip("-.") or "clip"
    output_filename = f"{safe_stem}-clip.{output_format}"
    output_path = job_output_dir / output_filename
    jobs[job_id] = {
        "id": job_id,
        "status": "Queued",
        "progress": 0,
        "input_path": str(input_path),
        "output_path": str(output_path),
        "output_filename": output_filename,
        "output_size": None,
        "error": None,
        "start": start,
        "end": end,
        "end_mode": end_mode,
        "resolution": resolution,
        "output_format": output_format,
    }
    background_tasks.add_task(process_job, job_id)
    return public_job(jobs[job_id])


@app.post("/api/jobs/mix", status_code=202)
async def create_mix_job(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    track_settings: str = Form(...),
    output_format: str = Form("mp3"),
    start_time: str | None = Form(None),
    end_time: str | None = Form(None),
    end_mode: str = Form("end"),
    noise_reduction: bool = Form(False),
    effect: str = Form("none"),
) -> dict[str, Any]:
    if not files or len(files) > 12:
        raise HTTPException(status_code=422, detail="Add between 1 and 12 audio tracks.")
    if output_format not in MIX_OUTPUTS:
        raise HTTPException(status_code=422, detail="Mix output must be mp3, wav, or webm.")
    if end_mode not in {"end", "duration"}:
        raise HTTPException(status_code=422, detail="End mode must be end or duration.")
    if effect not in {"none", "voice", "warm"}:
        raise HTTPException(status_code=422, detail="Choose a supported mix effect.")
    try:
        settings = json.loads(track_settings)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=422, detail="Track settings must be valid JSON.") from exc
    if not isinstance(settings, list) or len(settings) != len(files):
        raise HTTPException(status_code=422, detail="Track settings must match the uploaded tracks.")

    start = parse_time(start_time, "Start time")
    end = parse_time(end_time, "End time / duration")
    if end is not None and end_mode == "duration" and end <= 0:
        raise HTTPException(status_code=422, detail="Duration must be greater than zero.")
    if end is not None and end_mode == "end" and end <= (start or 0):
        raise HTTPException(status_code=422, detail="End time must be later than start time.")

    clean_settings: list[dict[str, float]] = []
    for setting in settings:
        if not isinstance(setting, dict):
            raise HTTPException(status_code=422, detail="Each track setting must be an object.")
        try:
            offset = float(setting["offset"])
            volume = float(setting["volume"])
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="Track offset and volume must be numbers.") from exc
        if not math.isfinite(offset) or offset < 0 or offset > 3600:
            raise HTTPException(status_code=422, detail="Track offsets must be between 0 and 3600 seconds.")
        if not math.isfinite(volume) or volume < 0 or volume > 2:
            raise HTTPException(status_code=422, detail="Track volume must be between 0 and 2.")
        clean_settings.append({"offset": offset, "volume": volume})

    for upload in files:
        if Path(upload.filename or "").suffix.lower() not in ALLOWED_INPUTS:
            raise HTTPException(status_code=415, detail="Tracks must be MP4, WebM, or MP3 files.")

    job_id = str(uuid.uuid4())
    job_upload_dir = UPLOAD_DIR / job_id
    job_output_dir = OUTPUT_DIR / job_id
    job_upload_dir.mkdir(parents=True, exist_ok=True)
    job_output_dir.mkdir(parents=True, exist_ok=True)
    input_paths: list[str] = []
    total_size = 0
    try:
        for index, upload in enumerate(files):
            suffix = Path(upload.filename or "").suffix.lower()
            input_path = job_upload_dir / f"track-{index}{suffix}"
            size = 0
            with input_path.open("wb") as destination:
                while True:
                    chunk = await upload.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    total_size += len(chunk)
                    if total_size > MAX_UPLOAD_BYTES:
                        raise HTTPException(status_code=413, detail="Combined track uploads exceed the 250 MB limit.")
                    destination.write(chunk)
            if size == 0:
                raise HTTPException(status_code=400, detail=f"Track {index + 1} is empty.")
            input_paths.append(str(input_path))
    except Exception:
        shutil.rmtree(job_upload_dir, ignore_errors=True)
        shutil.rmtree(job_output_dir, ignore_errors=True)
        raise
    finally:
        for upload in files:
            await upload.close()

    output_filename = f"clipforge-mix-{job_id[:8]}.{output_format}"
    output_path = job_output_dir / output_filename
    jobs[job_id] = {
        "id": job_id,
        "status": "Queued",
        "progress": 0,
        "input_paths": input_paths,
        "output_path": str(output_path),
        "output_filename": output_filename,
        "output_size": None,
        "error": None,
        "output_format": output_format,
        "track_settings": clean_settings,
        "start": start,
        "end": end,
        "end_mode": end_mode,
        "noise_reduction": noise_reduction,
        "effect": effect,
    }
    background_tasks.add_task(process_mix_job, job_id)
    return public_job(jobs[job_id])


def public_job(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": job["id"],
        "status": job["status"],
        "progress": job["progress"],
        "output_filename": job["output_filename"],
        "output_size": job["output_size"],
        "error": job["error"],
    }


async def probe_duration(input_path: str) -> float | None:
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        return None
    process = await asyncio.create_subprocess_exec(
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        input_path,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, _ = await process.communicate()
    if process.returncode != 0:
        return None
    try:
        duration = float(stdout.decode("utf-8").strip())
        return duration if math.isfinite(duration) and duration > 0 else None
    except ValueError:
        return None


async def process_job(job_id: str) -> None:
    job = jobs[job_id]
    job["status"] = "Processing"
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        job["status"] = "Failed"
        job["error"] = "FFmpeg is not installed or is not on PATH."
        return

    input_path = job["input_path"]
    output_path = job["output_path"]
    duration = await probe_duration(input_path)
    command = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-progress", "pipe:1", "-nostats"]
    if job["start"] is not None:
        command.extend(["-ss", str(job["start"])])
    command.extend(["-i", input_path])

    trim_duration: float | None = None
    if job["end"] is not None:
        if job["end_mode"] == "duration":
            trim_duration = job["end"]
        elif job["start"] is not None:
            trim_duration = job["end"] - job["start"]
        else:
            trim_duration = job["end"]
    if trim_duration is not None:
        command.extend(["-t", str(trim_duration)])

    output_format = job["output_format"]
    if output_format == "mp3":
        command.extend(["-vn", "-c:a", "libmp3lame", "-q:a", "2"])
    else:
        height = RESOLUTIONS[job["resolution"]]
        if height is not None:
            command.extend(["-vf", f"scale=-2:{height}"])
        if output_format == "mp4":
            command.extend(["-c:v", "libx264", "-preset", "medium", "-crf", "23", "-c:a", "aac", "-movflags", "+faststart"])
        else:
            command.extend(["-c:v", "libvpx-vp9", "-crf", "32", "-b:v", "0", "-c:a", "libopus"])
    command.append(output_path)

    process: asyncio.subprocess.Process | None = None
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stderr_task = asyncio.create_task(process.stderr.read())
        while True:
            line = await process.stdout.readline()
            if not line:
                break
            key, separator, value = line.decode("utf-8", errors="replace").strip().partition("=")
            if separator and key == "out_time_ms" and duration:
                try:
                    elapsed = int(value) / 1_000_000
                    effective_duration = trim_duration or max(duration - (job["start"] or 0), 0.001)
                    job["progress"] = min(99, max(0, int(elapsed / effective_duration * 100)))
                except ValueError:
                    pass
            elif separator and key == "progress" and value == "end":
                job["progress"] = 99

        return_code = await process.wait()
        stderr = (await stderr_task).decode("utf-8", errors="replace").strip()
        if return_code != 0:
            job["status"] = "Failed"
            job["error"] = stderr[-1000:] or f"FFmpeg exited with code {return_code}."
            return
        job["status"] = "Completed"
        job["progress"] = 100
        job["output_size"] = Path(output_path).stat().st_size
    except Exception as exc:
        if process is not None and process.returncode is None:
            process.kill()
            await process.wait()
        job["status"] = "Failed"
        job["error"] = str(exc)[:1000]
    finally:
        shutil.rmtree(Path(input_path).parent, ignore_errors=True)


async def process_mix_job(job_id: str) -> None:
    job = jobs[job_id]
    job["status"] = "Processing"
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        job["status"] = "Failed"
        job["error"] = "FFmpeg is not installed or is not on PATH."
        return

    input_paths = job["input_paths"]
    output_path = job["output_path"]
    durations = await asyncio.gather(*(probe_duration(path) for path in input_paths))
    project_duration = max(
        (duration or 0) + setting["offset"]
        for duration, setting in zip(durations, job["track_settings"])
    )
    trim_duration: float | None = None
    if job["end"] is not None:
        trim_duration = (
            job["end"]
            if job["end_mode"] == "duration"
            else job["end"] - (job["start"] or 0)
        )
    effective_duration = trim_duration or max(project_duration - (job["start"] or 0), 0.001)

    command = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-progress", "pipe:1", "-nostats"]
    for input_path in input_paths:
        command.extend(["-i", input_path])

    filters: list[str] = []
    track_labels: list[str] = []
    for index, setting in enumerate(job["track_settings"]):
        delay_ms = round(setting["offset"] * 1000)
        filter_parts = [
            "aresample=44100",
            "aformat=sample_fmts=fltp:channel_layouts=stereo",
            "asetpts=PTS-STARTPTS",
        ]
        if job["noise_reduction"]:
            filter_parts.append("afftdn=nf=-25")
        if job["effect"] == "voice":
            filter_parts.extend(["highpass=f=80", "equalizer=f=2500:t=q:w=1:g=2"])
        elif job["effect"] == "warm":
            filter_parts.append("equalizer=f=180:t=q:w=1:g=2")
        filter_parts.extend(
            [
                f"volume={setting['volume']:.6f}",
                f"adelay={delay_ms}|{delay_ms}",
            ]
        )
        label = f"track{index}"
        filters.append(f"[{index}:a:0]{','.join(filter_parts)}[{label}]")
        track_labels.append(f"[{label}]")

    filters.append(
        f"{''.join(track_labels)}amix=inputs={len(track_labels)}:duration=longest:dropout_transition=0[mixed]"
    )
    mix_output_label = "mixed"
    trim_parts: list[str] = []
    if job["start"] is not None:
        trim_parts.append(f"start={job['start']:.6f}")
    if trim_duration is not None:
        trim_parts.append(f"duration={trim_duration:.6f}")
    if trim_parts:
        filters.append(f"[mixed]atrim={':'.join(trim_parts)},asetpts=PTS-STARTPTS[trimmed]")
        mix_output_label = "trimmed"

    command.extend(["-filter_complex", ";".join(filters), "-map", f"[{mix_output_label}]", "-vn"])
    if job["output_format"] == "mp3":
        command.extend(["-c:a", "libmp3lame", "-q:a", "2"])
    elif job["output_format"] == "wav":
        command.extend(["-c:a", "pcm_s16le"])
    else:
        command.extend(["-c:a", "libopus", "-b:a", "160k"])
    command.append(output_path)

    process: asyncio.subprocess.Process | None = None
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stderr_task = asyncio.create_task(process.stderr.read())
        while True:
            line = await process.stdout.readline()
            if not line:
                break
            key, separator, value = line.decode("utf-8", errors="replace").strip().partition("=")
            if separator and key == "out_time_ms":
                try:
                    elapsed = int(value) / 1_000_000
                    job["progress"] = min(99, max(0, int(elapsed / effective_duration * 100)))
                except ValueError:
                    pass
            elif separator and key == "progress" and value == "end":
                job["progress"] = 99

        return_code = await process.wait()
        stderr = (await stderr_task).decode("utf-8", errors="replace").strip()
        if return_code != 0:
            job["status"] = "Failed"
            job["error"] = stderr[-1000:] or f"FFmpeg exited with code {return_code}."
            return
        job["status"] = "Completed"
        job["progress"] = 100
        job["output_size"] = Path(output_path).stat().st_size
    except Exception as exc:
        if process is not None and process.returncode is None:
            process.kill()
            await process.wait()
        job["status"] = "Failed"
        job["error"] = str(exc)[:1000]
    finally:
        shutil.rmtree(Path(input_paths[0]).parent, ignore_errors=True)


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str) -> dict[str, Any]:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return public_job(job)


@app.get("/api/jobs/{job_id}/download")
async def download_job(job_id: str) -> FileResponse:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job["status"] != "Completed" or not Path(job["output_path"]).is_file():
        raise HTTPException(status_code=409, detail="This job has no completed output to download.")
    media_type = {
        "mp4": "video/mp4",
        "webm": "video/webm",
        "mp3": "audio/mpeg",
        "wav": "audio/wav",
    }[job["output_format"]]
    return FileResponse(job["output_path"], filename=job["output_filename"], media_type=media_type)
