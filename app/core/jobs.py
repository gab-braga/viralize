"""Fila simples de processamentos em segundo plano, compartilhada pelas ferramentas."""

import logging
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .config import JOB_TTL_HOURS, MAX_WORKERS, STORAGE_DIR

log = logging.getLogger(__name__)


class JobError(Exception):
    """Erro com mensagem amigável para mostrar ao usuário."""


@dataclass
class Job:
    id: str
    tool: str
    label: str = ""
    status: str = "queued"  # queued | running | done | error
    stage: str = "Na fila"
    progress: float | None = None  # 0–100, ou None quando indeterminado
    error: str | None = None
    file_path: Path | None = None
    download_name: str | None = None
    created_at: float = field(default_factory=time.time)
    meta: dict[str, Any] = field(default_factory=dict)  # dados públicos (vão para a API)

    @property
    def dir(self) -> Path:
        return STORAGE_DIR / self.tool / self.id

    def update(self, **changes: Any) -> None:
        for key, value in changes.items():
            setattr(self, key, value)

    def public(self) -> dict[str, Any]:
        size = None
        if self.file_path and self.file_path.exists():
            size = self.file_path.stat().st_size
        return {
            "id": self.id,
            "tool": self.tool,
            "label": self.label,
            "status": self.status,
            "stage": self.stage,
            "progress": self.progress,
            "error": self.error,
            "download_name": self.download_name,
            "file_size": size,
            "meta": self.meta,
        }


class JobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=MAX_WORKERS, thread_name_prefix="job")

    def create(self, tool: str, label: str = "") -> Job:
        """Registra um job (com sua pasta) sem iniciar; útil para preparar arquivos antes."""
        self.cleanup_expired()
        job = Job(id=uuid.uuid4().hex[:12], tool=tool, label=label)
        job.dir.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._jobs[job.id] = job
        return job

    def start(self, job: Job, func: Callable[..., None], *args: Any, **kwargs: Any) -> None:
        self._executor.submit(self._run, job, func, args, kwargs)

    def submit(self, tool: str, func: Callable[..., None], *args: Any, label: str = "", **kwargs: Any) -> Job:
        job = self.create(tool, label)
        self.start(job, func, *args, **kwargs)
        return job

    def discard(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.pop(job_id, None)
        if job:
            shutil.rmtree(job.dir, ignore_errors=True)

    def get(self, job_id: str, tool: str | None = None) -> Job | None:
        job = self._jobs.get(job_id)
        if job and tool and job.tool != tool:
            return None
        return job

    def _run(self, job: Job, func: Callable[..., None], args: tuple, kwargs: dict) -> None:
        job.update(status="running", stage="Iniciando")
        try:
            func(job, *args, **kwargs)
            job.update(status="done", stage="Concluído", progress=100)
        except JobError as exc:
            job.update(status="error", stage="Falhou", error=str(exc))
        except Exception as exc:  # noqa: BLE001 - qualquer falha vira mensagem para o usuário
            log.exception("Job %s falhou", job.id)
            job.update(status="error", stage="Falhou", error=f"Erro inesperado: {exc}")

    def cleanup_expired(self) -> None:
        limit = time.time() - JOB_TTL_HOURS * 3600
        with self._lock:
            expired = [j for j in self._jobs.values() if j.created_at < limit and j.status in ("done", "error")]
            for job in expired:
                self._jobs.pop(job.id, None)
        for job in expired:
            shutil.rmtree(job.dir, ignore_errors=True)


def clear_orphan_storage() -> None:
    """Na inicialização não há jobs em memória: remove arquivos de execuções anteriores."""
    if STORAGE_DIR.exists():
        for tool_dir in STORAGE_DIR.iterdir():
            if tool_dir.is_dir():
                shutil.rmtree(tool_dir, ignore_errors=True)


jobs = JobManager()
