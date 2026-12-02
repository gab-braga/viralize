"""Utilitários de YouTube (yt-dlp) compartilhados entre as ferramentas."""

import logging
import re
import shutil
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yt_dlp

from .config import BIN_DIR
from .ffmpeg import setup_ffmpeg
from .jobs import JobError

log = logging.getLogger(__name__)

YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "youtube-nocookie.com",
    "www.youtube-nocookie.com",
}

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


class _YtdlpLogger:
    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        log.warning("yt-dlp: %s", _ANSI.sub("", msg))

    def error(self, msg: str) -> None:
        log.error("yt-dlp: %s", _ANSI.sub("", msg))


def validate_url(url: str) -> str:
    url = (url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or (parsed.hostname or "").lower() not in YOUTUBE_HOSTS:
        raise JobError("Informe um link válido do YouTube (youtube.com ou youtu.be).")
    return url


def base_options() -> dict[str, Any]:
    ffmpeg = setup_ffmpeg()
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": False,
        "noprogress": True,
        "noplaylist": True,
        "logger": _YtdlpLogger(),
        "ffmpeg_location": str(BIN_DIR) if ffmpeg.startswith(str(BIN_DIR)) else ffmpeg,
    }
    # O YouTube exige um runtime JavaScript para liberar os formatos.
    runtimes = {name: {} for name in ("deno", "node", "bun") if shutil.which(name)}
    if runtimes:
        opts["js_runtimes"] = runtimes
    return opts


def friendly_error(exc: Exception) -> str:
    msg = _ANSI.sub("", str(exc)).replace("ERROR: ", "").strip()
    lower = msg.lower()
    if "private video" in lower:
        return "Este vídeo é privado."
    if "sign in to confirm your age" in lower or "age-restricted" in lower:
        return "Vídeo com restrição de idade; não é possível baixar sem login."
    if "sign in to confirm" in lower:
        return "O YouTube pediu verificação anti-bot. Tente novamente em alguns minutos."
    if "video unavailable" in lower or "not available" in lower:
        return "Vídeo indisponível (removido, bloqueado na região ou link incorreto)."
    if "unsupported url" in lower:
        return "Link não suportado. Use o link de um vídeo do YouTube."
    return msg or "Falha ao acessar o vídeo."


def fetch_info(url: str, ydl: yt_dlp.YoutubeDL | None = None) -> dict[str, Any]:
    """Extrai os metadados do vídeo.

    Para baixar em seguida, passe o mesmo `ydl` que fará o download: as URLs dos
    streams ficam presas à sessão (cookies) de quem extraiu, e outra instância leva 403.
    """
    url = validate_url(url)
    try:
        if ydl is not None:
            info = ydl.extract_info(url, download=False)
        else:
            with yt_dlp.YoutubeDL(base_options()) as own:
                info = own.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as exc:
        raise JobError(friendly_error(exc)) from exc
    if not info or info.get("_type") == "playlist":
        raise JobError("Informe o link de um único vídeo, não de uma playlist.")
    if info.get("live_status") in ("is_live", "is_upcoming", "post_live"):
        raise JobError("Transmissões ao vivo ou agendadas não são suportadas.")
    return info


def video_format_options(height: int | None) -> dict[str, Any]:
    """Opções do yt-dlp para vídeo MP4 até `height` (None = melhor disponível)."""
    if height:
        fmt = f"bv*[height<={height}]+ba/b[height<={height}]/bv*+ba/b"
    else:
        fmt = "bv*+ba/b"
    return {
        "format": fmt,
        # Maior resolução/fps primeiro; no empate, H.264 + AAC (mais compatível).
        "format_sort": ["res", "fps", "vcodec:h264", "acodec:m4a"],
        "merge_output_format": "mp4",
    }


def downloaded_file(result: dict[str, Any], folder: Path) -> Path:
    """Caminho do arquivo gerado por `process_ie_result(download=True)`."""
    for item in result.get("requested_downloads") or []:
        path = item.get("filepath")
        if path and Path(path).exists():
            return Path(path)
    files = [p for p in folder.iterdir() if p.is_file() and not p.name.endswith((".part", ".ytdl"))]
    if not files:
        raise JobError("O download terminou sem gerar arquivo.")
    return max(files, key=lambda p: p.stat().st_mtime)


def safe_filename(name: str, max_len: int = 120) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name or "").strip(" .")
    name = re.sub(r"\s+", " ", name)
    return (name[:max_len].rstrip(" .") or "video")
