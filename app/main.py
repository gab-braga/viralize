import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.core.config import APP_DIR
from app.core.ffmpeg import setup_ffmpeg
from app.core.jobs import clear_orphan_storage
from app.core.templating import templates
from app.tools.downloader.router import router as downloader_router
from app.tools.caption.router import router as caption_router
from app.tools.shorts.router import router as shorts_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_ffmpeg()
    clear_orphan_storage()
    yield


app = FastAPI(title="Viralize", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
app.include_router(downloader_router)
app.include_router(shorts_router)
app.include_router(caption_router)


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    return templates.TemplateResponse(request, "home.html", {"active": "home"})
