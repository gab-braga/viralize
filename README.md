# Viralize

Suíte de ferramentas para criadores de conteúdo (Python + FastAPI + HTML/CSS).

## Ferramentas

| Ferramenta | Status | O que faz |
|---|---|---|
| **Downloader** | ✅ | Baixa vídeos públicos do YouTube em qualquer qualidade disponível (até 4K/8K), só o áudio (MP3/M4A) e, opcionalmente, apenas um trecho (início/fim). |
| **Cortes para Shorts** | ✅ | Transcreve o vídeo (Whisper), a IA escolhe os trechos com mais potencial viral (seguindo [docs/Algoritmo-YouTube-Shorts.md](docs/Algoritmo-YouTube-Shorts.md)) e entrega os cortes em MP4, no formato original, com título, descrição, hashtags e nota. |

## Como rodar

Requisitos: Python 3.11+ e Node.js (o YouTube exige um runtime JavaScript para liberar os formatos; Deno ou Bun também servem). O FFmpeg do sistema é usado se existir; senão o app usa o binário empacotado pelo `imageio-ffmpeg`, sem instalação manual.

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env          # e preencha OPENAI_API_KEY (Linux/macOS: cp)
python -m app                   # abre em http://127.0.0.1:8000
```

### Cortes para Shorts: como funciona

1. Baixa só o áudio e o converte para MP3 mono leve. Se passar dos 25 MB da API, divide em partes de 20 min.
2. Transcreve com `whisper-1`, com horário de cada frase.
3. O modelo de `OPENAI_MODEL` recebe a transcrição e devolve os cortes via Structured Outputs: início, fim, título, descrição, hashtags, nota e motivo.
4. O código encaixa os cortes nos limites das falas, impõe a duração mínima e máxima e remove sobreposições.
5. Baixa só os trechos escolhidos, com corte preciso, sem baixar o vídeo inteiro.

Custo aproximado: US$0,006 por minuto de áudio (Whisper), mais a análise (centavos com `gpt-4.1-mini`).

## Estrutura

```
app/
  main.py               # FastAPI: registra as rotas de cada ferramenta
  core/                 # base compartilhada pelas ferramentas
    jobs.py             #   fila de processamentos em segundo plano + progresso
    youtube.py          #   yt-dlp: validação de link, metadados, erros amigáveis
    ffmpeg.py           #   localiza/provisiona o FFmpeg
    timeutils.py        #   hh:mm:ss <-> segundos
    ai.py               #   cliente OpenAI + erros amigáveis
  tools/
    __init__.py         # registro das ferramentas (menu e página inicial)
    downloader/         # router.py (páginas + API) e service.py (lógica)
    shorts/             # service.py (pipeline), transcribe.py (Whisper), analyze.py (prompt + ajuste)
  templates/            # Jinja2 (base.html com o menu da suíte)
  static/               # CSS e JS
storage/                # arquivos gerados (apagados após 24h e a cada reinício)
```

Para adicionar uma ferramenta: crie `app/tools/<nome>/` com `router.py` e `service.py`, registre em `app/tools/__init__.py` e inclua o router em `app/main.py`.

## Ideias futuras

### Cortes para Shorts: detectar risos e aplausos

O Whisper não marca de forma confiável sons que não são fala (risos, aplausos, gritos de plateia), e esses momentos costumam ser os mais virais.

- **Proposta:** usar um modelo de classificação de áudio treinado no AudioSet, como o AST (`MIT/ast-finetuned-audioset-10-10-0.4593`, via `transformers`), rodando localmente. As classes de interesse são *Laughter*, *Applause*, *Cheering* e *Crowd*.
- **Integração:**
  1. Analisar o áudio em janelas de alguns segundos e gerar uma linha do tempo de eventos com confiança (ex.: `12:31–12:35 RISOS 0.87`).
  2. Inserir esses eventos como marcações na transcrição enviada à IA.
  3. No prompt, tratar riso e aplauso como sinal forte e incluir a reação no corte (começar antes da piada e terminar depois do riso).
- **Custo:** sem custo de API. Exige PyTorch CPU e o download do modelo (estimativa: algumas centenas de MB, não medido). O processamento estimado é de um a poucos minutos por hora de vídeo em CPU, também a medir.
- **Alternativas descartadas:**
  - picos de volume: não distinguem riso de música ou grito;
  - modelos de áudio da OpenAI (gpt-4o-audio): caros e com horários imprecisos.

## Notas

- Trechos são cortados com precisão de frame (recodifica nas bordas), por isso saem em H.264 mesmo quando a fonte é VP9/AV1.
- Baixe apenas conteúdo que você tem direito de usar.
