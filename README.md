# Viralize

Suíte de ferramentas para criadores de conteúdo (Python + FastAPI + HTML/CSS).

## Ferramentas

| Ferramenta | Status | O que faz |
|---|---|---|
| **Downloader** | ✅ | Baixa vídeos públicos do YouTube em qualquer qualidade disponível (até 4K/8K), só o áudio (MP3/M4A) e, opcionalmente, apenas um trecho (início/fim). |
| **Cortes para Shorts** | 🚧 | IA (Whisper + OpenAI) escolhe os melhores trechos e gera cortes. |

## Como rodar

Requisitos: Python 3.11+ e Node.js (o YouTube exige um runtime JavaScript para liberar os formatos; Deno ou Bun também servem). O FFmpeg do sistema é usado se existir; senão o app usa o binário empacotado pelo `imageio-ffmpeg`, sem instalação manual.

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
python -m app                   # abre em http://127.0.0.1:8000
```

## Estrutura

```
app/
  main.py               # FastAPI: registra as rotas de cada ferramenta
  core/                 # base compartilhada pelas ferramentas
    jobs.py             #   fila de processamentos em segundo plano + progresso
    youtube.py          #   yt-dlp: validação de link, metadados, erros amigáveis
    ffmpeg.py           #   localiza/provisiona o FFmpeg
    timeutils.py        #   hh:mm:ss <-> segundos
  tools/
    __init__.py         # registro das ferramentas (menu e página inicial)
    downloader/         # router.py (páginas + API) e service.py (lógica)
  templates/            # Jinja2 (base.html com o menu da suíte)
  static/               # CSS e JS
storage/                # arquivos gerados (apagados após 24h e a cada reinício)
```

Para adicionar uma ferramenta: crie `app/tools/<nome>/` com `router.py` e `service.py`, registre em `app/tools/__init__.py` e inclua o router em `app/main.py`.

## Notas

- Trechos são cortados com precisão de frame (recodifica nas bordas), por isso saem em H.264 mesmo quando a fonte é VP9/AV1.
- Baixe apenas conteúdo que você tem direito de usar.
