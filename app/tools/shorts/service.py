"""Pipeline: legendas do YouTube → IA escolhe trechos → links para assistir e baixar cada trecho."""

import json
import math
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import yt_dlp

from app.core.config import OPENAI_MODEL
from app.core.jobs import Job, JobError
from app.core.timeutils import format_timestamp
from app.core.youtube import base_options, fetch_info, validate_url

from .analyze import find_clips
from .transcript import fetch_transcript


@dataclass
class ShortsRequest:
    url: str
    count: int = 5
    min_duration: int = 20
    max_duration: int = 60

    def validate(self) -> None:
        self.url = validate_url(self.url)
        if not 1 <= self.count <= 10:
            raise JobError("A quantidade de cortes deve ser entre 1 e 10.")
        if not 5 <= self.min_duration <= 170:
            raise JobError("A duração mínima deve ser entre 5 e 170 segundos.")
        if not self.min_duration + 5 <= self.max_duration <= 180:
            raise JobError("A duração máxima deve ser até 180s e pelo menos 5s maior que a mínima.")

    def describe(self) -> str:
        return f"{self.count} cortes · {self.min_duration}–{self.max_duration}s"


def run_shorts(job: Job, req: ShortsRequest) -> None:
    with yt_dlp.YoutubeDL(base_options()) as ydl:
        job.update(stage="Lendo informações do vídeo", progress=None)
        info = fetch_info(req.url, ydl)
        duration = float(info.get("duration") or 0)
        if duration and duration < req.min_duration:
            raise JobError(f"O vídeo tem só {duration:.0f}s, menos que a duração mínima do corte ({req.min_duration}s).")
        job.meta.update({
            "video_id": info.get("id"),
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

    job.meta["clips"] = [_public_clip(i, clip, info["id"]) for i, clip in enumerate(clips, 1)]


def _public_clip(index: int, clip: dict[str, Any], video_id: str) -> dict[str, Any]:
    # Segundos inteiros, arredondando para fora: nunca corta o começo nem o fim da fala.
    start = math.floor(clip["start"])
    end = math.ceil(clip["end"])
    start_label, end_label = format_timestamp(start), format_timestamp(end)
    watch_url = f"https://www.youtube.com/watch?v={video_id}"
    return {
        **clip,
        "index": index,
        "start_s": start,
        "end_s": end,
        "duration": end - start,
        "start_label": start_label,
        "end_label": end_label,
        "youtube_url": f"{watch_url}&t={start}s",
        "embed_url": f"https://www.youtube.com/embed/{video_id}?" + urlencode({"start": start, "end": end, "rel": 0}),
        "downloader_url": "/downloader?" + urlencode({"url": watch_url, "start": start_label, "end": end_label}),
    }
