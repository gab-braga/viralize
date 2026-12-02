"""Localiza o FFmpeg: usa o do sistema ou o binário empacotado pelo imageio-ffmpeg."""

import os
import re
import shutil
import subprocess
from dataclasses import dataclass

from .config import BIN_DIR

_FFMPEG: str | None = None


def setup_ffmpeg() -> str:
    """Garante um executável `ffmpeg` acessível pelo PATH do processo.

    O yt-dlp procura um arquivo chamado exatamente `ffmpeg(.exe)` no PATH, então o
    binário do imageio-ffmpeg é copiado para `bin/` com esse nome.
    """
    global _FFMPEG
    if _FFMPEG:
        return _FFMPEG

    system = shutil.which("ffmpeg")
    if system:
        _FFMPEG = system
        return system

    import imageio_ffmpeg

    BIN_DIR.mkdir(parents=True, exist_ok=True)
    target = BIN_DIR / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    if not target.exists():
        shutil.copy2(imageio_ffmpeg.get_ffmpeg_exe(), target)
        if os.name != "nt":
            target.chmod(0o755)

    os.environ["PATH"] = str(BIN_DIR) + os.pathsep + os.environ.get("PATH", "")
    _FFMPEG = str(target)
    return _FFMPEG


def ffmpeg_exe() -> str:
    return setup_ffmpeg()


@dataclass
class MediaInfo:
    duration: float | None
    has_audio: bool
    has_video: bool


def probe(path: str | os.PathLike) -> MediaInfo:
    """Lê duração e streams do arquivo (via `ffmpeg -i`, sem precisar do ffprobe)."""
    proc = subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-i", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    out = proc.stderr
    duration = None
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", out)
    if match:
        h, m, s = match.groups()
        duration = int(h) * 3600 + int(m) * 60 + float(s)
    return MediaInfo(
        duration=duration,
        has_audio=bool(re.search(r"Stream #.*: Audio:", out)),
        has_video=bool(re.search(r"Stream #.*: Video:", out)),
    )


def run_ffmpeg(args: list[str], action: str) -> None:
    """Executa o ffmpeg; em caso de falha levanta JobError com o fim do stderr."""
    from .jobs import JobError

    cmd = [ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise JobError(f"Falha ao {action}: {proc.stderr.strip()[-300:]}")
