"""Transcrição com timestamps via Whisper (OpenAI)."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from app.core.ai import get_client, openai_errors
from app.core.config import OPENAI_TRANSCRIBE_MODEL
from app.core.ffmpeg import run_ffmpeg

MAX_UPLOAD_BYTES = 24 * 1024 * 1024  # limite da API é 25 MB
CHUNK_SECONDS = 20 * 60


@dataclass
class Segment:
    start: float
    end: float
    text: str

    def to_dict(self) -> dict:
        return asdict(self)


def prepare_audio(source: Path, workdir: Path) -> list[tuple[Path, float]]:
    """Converte para MP3 mono leve e divide em partes se passar do limite da API.

    Retorna [(arquivo, deslocamento_em_segundos), ...].
    """
    target = workdir / "whisper.mp3"
    run_ffmpeg(
        ["-i", str(source), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "32k", str(target)],
        "preparar o áudio para transcrição",
    )
    if target.stat().st_size <= MAX_UPLOAD_BYTES:
        return [(target, 0.0)]

    chunk_dir = workdir / "chunks"
    chunk_dir.mkdir(exist_ok=True)
    run_ffmpeg(
        ["-i", str(target), "-f", "segment", "-segment_time", str(CHUNK_SECONDS),
         "-c", "copy", "-reset_timestamps", "1", str(chunk_dir / "chunk_%03d.mp3")],
        "dividir o áudio",
    )
    chunks = sorted(chunk_dir.glob("chunk_*.mp3"))
    return [(path, i * CHUNK_SECONDS) for i, path in enumerate(chunks)]


def transcribe(
    chunks: list[tuple[Path, float]],
    on_progress: Callable[[int, int], None] | None = None,
) -> tuple[list[Segment], str | None]:
    """Transcreve as partes em paralelo e devolve os segmentos com horário absoluto."""
    client = get_client()
    done = 0

    def work(item: tuple[Path, float]):
        nonlocal done
        path, offset = item
        with openai_errors("transcrever o áudio"), path.open("rb") as fh:
            resp = client.audio.transcriptions.create(
                model=OPENAI_TRANSCRIBE_MODEL,
                file=fh,
                response_format="verbose_json",
                timestamp_granularities=["segment"],
            )
        segments = [
            Segment(start=round(s.start + offset, 2), end=round(s.end + offset, 2), text=s.text.strip())
            for s in (resp.segments or [])
            if s.text and s.text.strip()
        ]
        done += 1
        if on_progress:
            on_progress(done, len(chunks))
        return segments, getattr(resp, "language", None)

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(work, chunks))

    segments = [seg for segs, _ in results for seg in segs]
    segments.sort(key=lambda s: s.start)
    language = next((lang for _, lang in results if lang), None)
    return segments, language
