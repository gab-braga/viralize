"""Download de vídeo/áudio do YouTube, completo ou de um intervalo."""

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yt_dlp
from yt_dlp.utils import download_range_func

from app.core.ffmpeg import ffmpeg_exe
from app.core.jobs import Job, JobError
from app.core.timeutils import format_timestamp, parse_timestamp
from app.core.youtube import base_options, fetch_info, friendly_error, safe_filename, validate_url

AUDIO_FORMATS = {
    "mp3": {"label": "MP3", "ext": "mp3", "args": ["-c:a", "libmp3lame"]},
    "m4a": {"label": "M4A (AAC)", "ext": "m4a", "args": ["-c:a", "aac", "-movflags", "+faststart"]},
}
AUDIO_BITRATES = [128, 192, 320]


def quality_label(height: int) -> str:
    return {4320: "8K (4320p)", 2160: "4K (2160p)", 1440: "2K (1440p)"}.get(height, f"{height}p")


def summarize_info(info: dict[str, Any]) -> dict[str, Any]:
    """Resumo do vídeo para a interface: metadados e qualidades disponíveis."""
    formats = info.get("formats") or []
    duration = info.get("duration")

    def _size(fmt: dict[str, Any]) -> int | None:
        size = fmt.get("filesize") or fmt.get("filesize_approx")
        if not size and fmt.get("tbr") and duration:
            size = int(fmt["tbr"] * 1000 / 8 * duration)  # estimativa pela taxa de bits
        return size

    audios = [f for f in formats if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none")]
    best_audio = max(audios, key=lambda f: (f.get("ext") == "m4a", f.get("abr") or 0), default=None)
    audio_size = _size(best_audio) if best_audio else None

    by_height: dict[int, list[dict[str, Any]]] = {}
    for f in formats:
        if f.get("vcodec") not in (None, "none") and f.get("height"):
            by_height.setdefault(int(f["height"]), []).append(f)

    qualities = []
    for height in sorted(by_height, reverse=True):
        # Mesma preferência do download: maior fps, depois H.264.
        chosen = max(
            by_height[height],
            key=lambda f: (f.get("fps") or 0, str(f.get("vcodec", "")).startswith("avc1"), f.get("tbr") or 0),
        )
        size = _size(chosen)
        if size and chosen.get("acodec") in (None, "none"):
            size = size + audio_size if audio_size else None
        fps = chosen.get("fps")
        qualities.append({
            "height": height,
            "label": quality_label(height) + (f" {int(fps)}fps" if fps and fps > 30 else ""),
            "size": size,
        })

    return {
        "id": info.get("id"),
        "title": info.get("title"),
        "channel": info.get("channel") or info.get("uploader"),
        "duration": info.get("duration"),
        "thumbnail": info.get("thumbnail"),
        "qualities": qualities,
        "audio_formats": [{"id": k, "label": v["label"]} for k, v in AUDIO_FORMATS.items()],
        "audio_bitrates": AUDIO_BITRATES,
    }


@dataclass
class DownloadRequest:
    url: str
    mode: str = "video"  # video | audio
    height: int | None = None  # None = melhor disponível
    audio_format: str = "mp3"
    audio_bitrate: int = 192
    start: str | None = None
    end: str | None = None

    def validate(self) -> None:
        self.url = validate_url(self.url)
        if self.mode not in ("video", "audio"):
            raise JobError("Modo inválido.")
        if self.mode == "audio":
            if self.audio_format not in AUDIO_FORMATS:
                raise JobError("Formato de áudio inválido.")
            if self.audio_bitrate not in AUDIO_BITRATES:
                raise JobError("Bitrate de áudio inválido.")
        # Valida a sintaxe dos tempos antes de entrar na fila.
        parse_timestamp(self.start)
        parse_timestamp(self.end)

    def describe(self) -> str:
        if self.mode == "audio":
            kind = f"Áudio {AUDIO_FORMATS[self.audio_format]['label']} {self.audio_bitrate} kbps"
        else:
            kind = f"Vídeo {quality_label(self.height)}" if self.height else "Vídeo (melhor qualidade)"
        if self.start or self.end:
            return f"{kind} · trecho {self.start or 'início'} → {self.end or 'fim'}"
        return kind


def resolve_interval(req: DownloadRequest, duration: float | None) -> tuple[float, float] | None:
    start = parse_timestamp(req.start)
    end = parse_timestamp(req.end)
    if start is None and end is None:
        return None
    start = start or 0.0
    if end is None:
        if not duration:
            raise JobError("Não foi possível obter a duração do vídeo; informe também o fim do trecho.")
        end = float(duration)
    if duration:
        if start >= duration:
            raise JobError(f"O início ({format_timestamp(start)}) passa da duração do vídeo ({format_timestamp(duration)}).")
        end = min(end, float(duration))
    if end - start < 1:
        raise JobError("O fim do trecho precisa ser pelo menos 1 segundo depois do início.")
    if duration and start == 0 and end >= duration:
        return None  # trecho = vídeo inteiro
    return start, end


def run_download(job: Job, req: DownloadRequest) -> None:
    job.update(stage="Lendo informações do vídeo")
    partial = {"active": False}
    opts = base_options()
    opts["progress_hooks"] = [_progress_hook(job, partial)]
    opts["postprocessor_hooks"] = [_postprocessor_hook(job)]

    if req.mode == "video":
        h = req.height
        if h:
            opts["format"] = f"bv*[height<={h}]+ba/b[height<={h}]/bv*+ba/b"
        else:
            opts["format"] = "bv*+ba/b"
        opts["format_sort"] = ["res", "fps", "vcodec:h264", "acodec:m4a"]
        opts["merge_output_format"] = "mp4"
        opts["outtmpl"] = str(job.dir / "video.%(ext)s")
    else:
        opts["format"] = "ba/b"
        opts["outtmpl"] = str(job.dir / "source.%(ext)s")

    with yt_dlp.YoutubeDL(opts) as ydl:
        # Extração e download na mesma instância (mesma sessão/cookies).
        info = fetch_info(req.url, ydl)
        interval = resolve_interval(req, info.get("duration"))
        job.meta.update({"title": info.get("title"), "thumbnail": info.get("thumbnail")})
        if interval:
            # Corte preciso: recodifica nas bordas em vez de cortar no keyframe mais próximo.
            ydl.params["download_ranges"] = download_range_func(None, [interval])
            ydl.params["force_keyframes_at_cuts"] = True
            partial["active"] = True
        try:
            result = ydl.process_ie_result(info, download=True)
        except yt_dlp.utils.DownloadError as exc:
            raise JobError(friendly_error(exc)) from exc

    downloaded = _downloaded_path(result, job.dir)

    if req.mode == "audio":
        downloaded = _convert_audio(job, downloaded, req, info)

    name = safe_filename(info.get("title") or "video")
    if interval:
        name += f" [{format_timestamp(interval[0], '-')} a {format_timestamp(interval[1], '-')}]"
    if req.mode == "video":
        height = (result.get("height") or req.height)
        if height:
            name += f" [{height}p]"
    job.update(file_path=downloaded, download_name=f"{name}{downloaded.suffix}")


def _downloaded_path(result: dict[str, Any], folder: Path) -> Path:
    for item in result.get("requested_downloads") or []:
        path = item.get("filepath")
        if path and Path(path).exists():
            return Path(path)
    files = [p for p in folder.iterdir() if p.is_file() and not p.name.endswith((".part", ".ytdl"))]
    if not files:
        raise JobError("O download terminou sem gerar arquivo.")
    return max(files, key=lambda p: p.stat().st_size)


def _convert_audio(job: Job, source: Path, req: DownloadRequest, info: dict[str, Any]) -> Path:
    job.update(stage=f"Convertendo para {AUDIO_FORMATS[req.audio_format]['label']}", progress=None)
    fmt = AUDIO_FORMATS[req.audio_format]
    target = job.dir / f"audio.{fmt['ext']}"
    cmd = [
        ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(source), "-vn",
        *fmt["args"], "-b:a", f"{req.audio_bitrate}k",
        "-metadata", f"title={info.get('title') or ''}",
        "-metadata", f"artist={info.get('channel') or info.get('uploader') or ''}",
        str(target),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise JobError(f"Falha ao converter o áudio: {proc.stderr.strip()[-300:]}")
    source.unlink(missing_ok=True)
    return target


def _progress_hook(job: Job, partial: dict[str, bool]):
    def hook(d: dict[str, Any]) -> None:
        if d.get("status") != "downloading":
            return
        fmt = d.get("info_dict") or {}
        has_video = fmt.get("vcodec") not in (None, "none")
        has_audio = fmt.get("acodec") not in (None, "none")
        what = "vídeo" if has_video and not has_audio else "áudio" if has_audio and not has_video else "vídeo e áudio"
        if partial["active"]:
            job.update(stage=f"Baixando e recortando o trecho ({what})", progress=None)
            return
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        done = d.get("downloaded_bytes") or 0
        job.update(stage=f"Baixando {what}", progress=round(done * 100 / total, 1) if total else None)

    return hook


def _postprocessor_hook(job: Job):
    def hook(d: dict[str, Any]) -> None:
        if d.get("status") == "started" and d.get("postprocessor") == "Merger":
            job.update(stage="Juntando vídeo e áudio", progress=None)

    return hook
