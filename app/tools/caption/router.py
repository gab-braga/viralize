from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse

from app.core.config import OPENAI_API_KEY, OPENAI_MODEL
from app.core.ffmpeg import probe
from app.core.jobs import jobs
from app.core.templating import templates
from app.core.timeutils import format_timestamp

from .service import (
    ALLOWED_EXTENSIONS,
    DEFAULT_STYLE,
    MAX_CONTEXT_CHARS,
    MAX_DURATION,
    MAX_UPLOAD_BYTES,
    STYLES,
    run_caption,
    style_options,
)

TOOL = "caption"
router = APIRouter()


@router.get("/legenda", response_class=HTMLResponse)
def page(request: Request):
    return templates.TemplateResponse(request, "caption.html", {
        "active": TOOL,
        "has_key": bool(OPENAI_API_KEY),
        "model": OPENAI_MODEL,
        "max_duration": MAX_DURATION,
        "max_mb": MAX_UPLOAD_BYTES // (1024 * 1024),
        "max_context": MAX_CONTEXT_CHARS,
        "extensions": ",".join(sorted(ALLOWED_EXTENSIONS)),
        "styles": style_options(),
        "default_style": DEFAULT_STYLE,
    })


@router.post("/api/caption/jobs")
async def create_job(video: UploadFile = File(...), context: str = Form(""), style: str = Form(DEFAULT_STYLE)):
    if not OPENAI_API_KEY:
        raise HTTPException(400, "Configure OPENAI_API_KEY no arquivo .env e reinicie o servidor.")
    if style not in STYLES:
        raise HTTPException(400, "Estilo inválido.")
    ext = Path(video.filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, f"Formato não suportado. Envie um destes: {', '.join(sorted(ALLOWED_EXTENSIONS))}.")
    context = context.strip()
    if len(context) > MAX_CONTEXT_CHARS:
        raise HTTPException(400, f"O contexto pode ter no máximo {MAX_CONTEXT_CHARS} caracteres.")

    job = jobs.create(TOOL, label=video.filename or "vídeo")
    target = job.dir / f"input{ext}"
    try:
        size = 0
        with target.open("wb") as out:
            while chunk := await video.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(400, f"O arquivo passa de {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
                out.write(chunk)

        info = await run_in_threadpool(probe, target)
        if not info.has_video or info.duration is None:
            raise HTTPException(400, "Não foi possível ler o vídeo. O arquivo pode estar corrompido.")
        if info.duration > MAX_DURATION + 0.5:
            raise HTTPException(
                400, f"O vídeo tem {format_timestamp(info.duration)}; o máximo é {format_timestamp(MAX_DURATION)}.",
            )
    except HTTPException:
        jobs.discard(job.id)
        raise

    job.meta["duration"] = round(info.duration, 1)
    jobs.start(job, run_caption, target, info.has_audio, context, style)
    return job.public()


@router.get("/api/caption/jobs/{job_id}")
def job_status(job_id: str):
    job = jobs.get(job_id, TOOL)
    if not job:
        raise HTTPException(404, "Processamento não encontrado (pode ter expirado).")
    return job.public()
