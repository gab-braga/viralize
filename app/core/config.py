"""Configurações globais da suíte."""

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env")

# OpenAI
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini").strip()
# whisper-1 é o modelo da API que devolve timestamps por segmento (verbose_json).
OPENAI_TRANSCRIBE_MODEL = os.getenv("OPENAI_TRANSCRIBE_MODEL", "whisper-1").strip()

APP_DIR = BASE_DIR / "app"
STORAGE_DIR = BASE_DIR / "storage"  # arquivos gerados pelas ferramentas
BIN_DIR = BASE_DIR / "bin"  # binários locais (ffmpeg empacotado)

# Arquivos gerados são apagados depois deste tempo.
JOB_TTL_HOURS = 24
# Quantos processamentos rodam ao mesmo tempo (os demais ficam na fila).
MAX_WORKERS = 2
