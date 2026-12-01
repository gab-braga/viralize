"""Configurações globais da suíte."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
APP_DIR = BASE_DIR / "app"
STORAGE_DIR = BASE_DIR / "storage"  # arquivos gerados pelas ferramentas
BIN_DIR = BASE_DIR / "bin"  # binários locais (ffmpeg empacotado)

# Arquivos gerados são apagados depois deste tempo.
JOB_TTL_HOURS = 24
# Quantos processamentos rodam ao mesmo tempo (os demais ficam na fila).
MAX_WORKERS = 2
