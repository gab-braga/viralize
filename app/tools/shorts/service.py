"""Pipeline: legendas do YouTube → IA escolhe trechos → baixa só os trechos escolhidos."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yt_dlp
from yt_dlp.utils import download_range_func

from app.core.config import OPENAI_MODEL
from app.core.jobs import Job, JobError
from app.core.timeutils import format_timestamp
from app.core.youtube import (
    base_options,
    fetch_info,
    friendly_error,
    safe_filename,
    validate_url,
    video_format_options,
)

from .analyze import find_clips
from .transcript import fetch_transcript

QUALITIES = [None, 2160, 1440, 1080, 720, 480, 360]


@dataclass
class ShortsRequest:
    url: str
    count: int = 5
    min_duration: int = 20
    max_duration: int = 60
    height: int | None = 1080

    def validate(self) -> None:
        self.url = validate_url(self.url)
        if not 1 <= self.count <= 10:
            raise JobError("A quantidade de cortes deve ser entre 1 e 10.")
        if not 5 <= self.min_duration <= 170:
            raise JobError("A duração mínima deve ser entre 5 e 170 segundos.")
        if not self.min_duration + 5 <= self.max_duration <= 180:
            raise JobError("A duração máxima deve ser até 180s e pelo menos 5s maior que a mínima.")
        if self.height not in QUALITIES:
            raise JobError("Qualidade inválida.")

    def describe(self) -> str:
        quality = f"até {self.height}p" if self.height else "melhor qualidade"
        return f"{self.count} cortes · {self.min_duration}–{self.max_duration}s · {quality}"


def run_shorts(job: Job, req: ShortsRequest) -> None:
    clips_dir = job.dir / "clips"
    clips_dir.mkdir(exist_ok=True)
    progress = {"finished": 0, "total": 0}

    opts = base_options()
    opts.update(video_format_options(req.height))
    opts.update({
        "outtmpl": str(clips_dir / "clip_%(section_start)s.%(ext)s"),
        "progress_hooks": [_clip_progress_hook(job, progress)],
        "force_keyframes_at_cuts": True,  # corte preciso em cada trecho
    })

    # Uma única sessão do yt-dlp para metadados, legendas e cortes (as URLs ficam presas à sessão).
    with yt_dlp.YoutubeDL(opts) as ydl:
        job.update(stage="Lendo informações do vídeo", progress=None)
        info = fetch_info(req.url, ydl)
        duration = float(info.get("duration") or 0)
        if duration and duration < req.min_duration:
            raise JobError(f"O vídeo tem só {duration:.0f}s, menos que a duração mínima do corte ({req.min_duration}s).")
        job.meta.update({
            "title": info.get("title"),
            "channel": info.get("channel") or info.get("uploader"),
            "thumbnail": info.get("thumbnail"),
            "duration": duration,
        })

        job.update(stage="Obtendo as legendas do YouTube")
        transcript = fetch_transcript(ydl, info)
        job.meta["transcript_source"] = transcript.source
        (job.dir / "transcript.json").write_text(
            json.dumps({
                "language": transcript.language,
                "source": transcript.source,
                "segments": [s.to_dict() for s in transcript.segments],
            }, ensure_ascii=False),
            encoding="utf-8",
        )

        job.update(stage=f"Analisando os melhores momentos ({OPENAI_MODEL})")
        clips = find_clips(
            transcript.segments,
            duration=duration or transcript.segments[-1].end,
            count=req.count,
            min_duration=req.min_duration,
            max_duration=req.max_duration,
            title=info.get("title") or "",
            language=transcript.language,
            source=transcript.source,
        )
        if not clips:
            raise JobError("A IA não encontrou trechos válidos com essas durações. Tente outro intervalo de duração.")

        # Todos os trechos numa só chamada; cada um vira um arquivo.
        progress["total"] = len(clips)
        job.update(stage=f"Cortando 1 de {len(clips)}", progress=0)
        ydl.params["download_ranges"] = download_range_func(None, [(c["start"], c["end"]) for c in clips])
        try:
            ydl.process_ie_result(info, download=True)
        except yt_dlp.utils.DownloadError as exc:
            raise JobError(friendly_error(exc)) from exc

    _publish_clips(job, clips_dir, clips)


def _clip_progress_hook(job: Job, progress: dict[str, int]):
    def hook(d: dict[str, Any]) -> None:
        if d.get("status") != "finished" or not progress["total"]:
            return
        progress["finished"] += 1
        done, total = progress["finished"], progress["total"]
        job.update(
            stage=f"Cortando {min(done + 1, total)} de {total}" if done < total else "Finalizando",
            progress=round(done * 100 / total),
        )

    return hook


def _publish_clips(job: Job, clips_dir: Path, clips: list[dict[str, Any]]) -> None:
    files = _map_clip_files(clips_dir, clips)
    title = safe_filename(job.meta.get("title") or "video", 80)
    public = []
    for i, clip in enumerate(clips, 1):
        path = files.get(i - 1)
        if not path:
            continue
        final = clips_dir / f"short_{i:02d}{path.suffix}"
        path.replace(final)
        job.files[str(i)] = final
        public.append({
            **clip,
            "index": i,
            "duration": round(clip["end"] - clip["start"], 1),
            "start_label": format_timestamp(clip["start"]),
            "end_label": format_timestamp(clip["end"]),
            "file_size": final.stat().st_size,
            "download_name": f"{i:02d} - {safe_filename(clip['title'], 70) or title}{final.suffix}",
        })
    if not public:
        raise JobError("Os cortes foram escolhidos, mas nenhum arquivo foi gerado.")
    job.meta["clips"] = public


def _map_clip_files(folder: Path, clips: list[dict[str, Any]]) -> dict[int, Path]:
    """Associa cada arquivo `clip_<início>.ext` ao corte com o início mais próximo."""
    mapping: dict[int, Path] = {}
    for path in folder.glob("clip_*"):
        if path.suffix in (".part", ".ytdl"):
            continue
        match = re.match(r"clip_([\d.]+)", path.stem)
        if not match:
            continue
        try:
            start = float(match.group(1).rstrip("."))
        except ValueError:
            continue
        idx = min(range(len(clips)), key=lambda i: abs(clips[i]["start"] - start))
        if abs(clips[idx]["start"] - start) < 0.5:
            mapping[idx] = path
    return mapping
