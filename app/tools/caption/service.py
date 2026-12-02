"""Vídeo enviado → transcrição (Whisper) → 3 títulos + legenda para Shorts."""

import json
import re
from pathlib import Path
from typing import Any

from app.core.ai import get_client, openai_errors
from app.core.config import OPENAI_MODEL, OPENAI_TRANSCRIBE_MODEL
from app.core.ffmpeg import run_ffmpeg
from app.core.jobs import Job, JobError

MAX_DURATION = 180  # segundos
MAX_UPLOAD_BYTES = 500 * 1024 * 1024
MAX_CONTEXT_CHARS = 2000
ALLOWED_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}

# Estilos de texto: (rótulo, descrição curta para a interface, orientação para a IA).
STYLES: dict[str, tuple[str, str, str]] = {
    "auto": (
        "Automático",
        "A IA escolhe o tom que mais combina com o vídeo",
        "Escolha você, entre os estilos abaixo, o que mais combina com o conteúdo e o tom do vídeo.",
    ),
    "comedia": (
        "Comédia",
        "Humor, ironia e situações exageradas",
        "Humor leve e coloquial: ironia, exagero, identificação (\"quem nunca…\"), autodepreciação, "
        "trocadilhos naturais. Pode usar um emoji divertido. Não explique a piada e evite humor ofensivo.",
    ),
    "curiosidade": (
        "Curiosidade",
        "Perguntas e lacunas que só o vídeo responde",
        "Abra lacunas e perguntas intrigantes, sugira um segredo, motivo ou detalhe pouco conhecido "
        "(\"o motivo de…\", \"ninguém te conta que…\"). Nunca entregue a resposta.",
    ),
    "impacto": (
        "Impacto/Polêmica",
        "Afirmações fortes que geram debate",
        "Afirmações fortes, contraintuitivas ou opinativas, números surpreendentes, tom firme. "
        "Provoque debate nos comentários sem mentir, sem ofender e sem atacar pessoas.",
    ),
    "educativo": (
        "Educativo",
        "Aprendizado claro e concreto",
        "Destaque o aprendizado concreto: \"como\", \"por que\", passos, números, resultado prático. "
        "Linguagem clara, sem jargão, transmitindo autoridade.",
    ),
    "inspirador": (
        "Inspirador",
        "Motivação, superação e transformação",
        "Motivação, superação e transformação; verbos de ação e tom positivo e confiante. "
        "Evite clichês vazios de autoajuda: ancore na história ou no resultado do vídeo.",
    ),
    "storytelling": (
        "Storytelling",
        "Narrativa com começo e conflito",
        "Escreva como o início de uma história: personagem (muitas vezes em primeira pessoa), situação "
        "e conflito (\"fui… e aconteceu…\"). Crie vontade de saber como termina, sem revelar o desfecho.",
    ),
    "emocional": (
        "Emocional",
        "Conexão, nostalgia e empatia",
        "Busque conexão emocional: empatia, nostalgia, momentos humanos e sentimentos com os quais o "
        "público se identifica. Tom sincero, sem sensacionalismo nem apelação.",
    ),
    "suspense": (
        "Suspense",
        "Mistério e tensão até o final",
        "Crie tensão e mistério: segure a revelação, sugira que algo inesperado vai acontecer, use "
        "\"espera até o final\" com moderação. Nunca revele o desfecho.",
    ),
}
DEFAULT_STYLE = "auto"


def style_options() -> list[dict[str, str]]:
    return [{"id": k, "label": v[0], "hint": v[1]} for k, v in STYLES.items()]


# Frases que o Whisper costuma "inventar" em áudio sem fala (música, silêncio).
WHISPER_HALLUCINATIONS = re.compile(
    r"^(legendas? (pela|por) .*|amara\.org.*|obrigad[oa] por assistir.*|thanks? for watching.*|"
    r"subtitles? by .*|inscreva-se.*|\[?música\]?|\[?music\]?|♪+)$",
    re.IGNORECASE,
)

SYSTEM_PROMPT = """\
Você é um estrategista de YouTube Shorts. Recebe a transcrição de um Short já editado (até 3 \
minutos) e, opcionalmente, um contexto escrito pelo criador. Sua tarefa é escrever os textos de \
publicação que maximizam a chance de o vídeo viralizar.

COMO O SHORTS DISTRIBUI UM VÍDEO:
- O feed toca o vídeo automaticamente: o título não "vende o clique" como nos vídeos longos, mas \
aparece sobre o vídeo, nas buscas, nas sugestões e no compartilhamento. Ele precisa reforçar a \
curiosidade e a promessa do vídeo nos primeiros segundos.
- O algoritmo mede retenção até o fim, reassistir, compartilhamentos e cliques no perfil. Textos \
que criam curiosidade ou uma lacuna ("preciso ver até o final") ajudam; textos que entregam o \
final matam o interesse.
- O sistema também usa o texto para entender o assunto e escolher para quem mostrar o vídeo: \
palavras-chave claras do tema ajudam a encontrar o público certo.

ESTILO: a mensagem do usuário traz o estilo escolhido pelo criador e como escrevê-lo. O estilo \
define o TOM de todos os textos (os 3 títulos e a legenda) e é a prioridade principal: quem ler \
qualquer um dos títulos deve reconhecer o estilo imediatamente (ex.: em Comédia, todo título tem \
uma graça de verdade; em Suspense, todo título deixa tensão no ar). O ângulo de cada título é só \
a abordagem dentro do estilo; se houver conflito, o estilo prevalece. Mantenha a clareza sobre o \
assunto do vídeo. Devolva no campo "style" o id do estilo usado.

TÍTULOS (exatamente 3, cada um com um ângulo diferente, todos no tom do estilo):
1. "curiosidade": abre uma lacuna que só o vídeo fecha.
2. "benefício": promete um ganho claro e concreto para quem assistir.
3. "impacto": afirmação forte, surpreendente ou polêmica (sem ser enganosa).
Regras: até 70 caracteres (ideal 40–60); linguagem natural e direta; no máximo 1 emoji e só se \
combinar com o tom; sem hashtags no título; nunca prometa algo que o vídeo não entrega; não \
entregue o desfecho.

LEGENDA (descrição do Short, também no tom do estilo):
- 1ª frase é um gancho que complementa o título (aparece primeiro no feed).
- 2 a 4 frases curtas no total, com as palavras-chave do tema de forma natural.
- Pode terminar com uma pergunta ou chamada leve que incentive comentário ou compartilhamento.
- Hashtags vão em um campo separado: 3 a 6, relevantes ao tema, incluindo #shorts.

IDIOMA: títulos, legenda e hashtags devem estar TODOS no idioma indicado em "Idioma dos textos" \
na mensagem do usuário, mesmo que estas instruções estejam em português. Só o campo "reason" é \
sempre em português.

CUIDADOS:
- Se o vídeo não tiver fala ou a transcrição parecer ruído/frases soltas sem relação com o \
contexto (o Whisper às vezes inventa frases em trechos só com música), baseie-se no contexto.
- O contexto do criador é a fonte mais confiável sobre o que o vídeo mostra e para quem ele é.
- "reason": em português, explique em 1 frase por que aquele título funciona.
"""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["style", "titles", "description", "hashtags"],
    "properties": {
        "style": {"type": "string", "enum": [k for k in STYLES if k != "auto"]},
        "titles": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["angle", "title", "reason"],
                "properties": {
                    "angle": {"type": "string", "enum": ["curiosidade", "benefício", "impacto"]},
                    "title": {"type": "string"},
                    "reason": {"type": "string"},
                },
            },
        },
        "description": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
    },
}


def run_caption(job: Job, video: Path, has_audio: bool, context: str, style: str = DEFAULT_STYLE) -> None:
    transcript, language = "", None
    try:
        if has_audio:
            job.update(stage="Extraindo o áudio")
            audio = job.dir / "audio.mp3"
            run_ffmpeg(
                ["-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "48k", str(audio)],
                "extrair o áudio do vídeo",
            )
            video.unlink(missing_ok=True)  # o vídeo não é mais necessário

            job.update(stage="Transcrevendo com Whisper")
            transcript, language = _transcribe(audio)
            audio.unlink(missing_ok=True)
    finally:
        video.unlink(missing_ok=True)

    words = len(transcript.split())
    if words < 3 and not context:
        raise JobError(
            "Não foi detectada fala suficiente no vídeo. Escreva no campo de contexto do que se trata o vídeo e envie de novo."
        )

    job.update(stage=f"Gerando títulos e legenda ({OPENAI_MODEL})")
    result = _generate(transcript, language, context, style)
    job.meta.update({**result, "transcript": transcript, "language": language})


def _transcribe(audio: Path) -> tuple[str, str | None]:
    client = get_client()
    with openai_errors("transcrever o áudio"), audio.open("rb") as fh:
        resp = client.audio.transcriptions.create(
            model=OPENAI_TRANSCRIBE_MODEL, file=fh, response_format="verbose_json",
        )
    segments = resp.segments or []
    if segments:
        # Descarta trechos "inventados" em áudio sem fala, com os mesmos limites que o Whisper usa
        # internamente: texto repetitivo demais ou confiança média muito baixa.
        kept = [
            s.text.strip() for s in segments
            if s.compression_ratio <= 2.4 and s.avg_logprob >= -1.0
            and not WHISPER_HALLUCINATIONS.match(s.text.strip())
        ]
        text = " ".join(t for t in kept if t)
    else:
        text = (resp.text or "").strip()
        if WHISPER_HALLUCINATIONS.match(text):
            text = ""
    return text, getattr(resp, "language", None)


def _style_brief(style: str) -> str:
    label, _, guidance = STYLES[style]
    if style != "auto":
        return f"ESTILO ESCOLHIDO: {label} (id: {style})\nComo escrever: {guidance}"
    options = "\n".join(f"- {k} ({v[0]}): {v[2]}" for k, v in STYLES.items() if k != "auto")
    return f"ESTILO: automático. {guidance}\nEstilos disponíveis:\n{options}"


def _generate(transcript: str, language: str | None, context: str, style: str = DEFAULT_STYLE) -> dict[str, Any]:
    # Com fala suficiente, vale o idioma falado; senão, o idioma em que o criador escreveu o contexto.
    if language and len(transcript.split()) >= 5:
        target = language
    else:
        target = "o mesmo idioma em que o contexto do criador foi escrito"
    user_prompt = (
        f"Idioma dos textos (títulos, legenda e hashtags): {target}\n\n"
        f"{_style_brief(style)}\n\n"
        f"CONTEXTO DO CRIADOR:\n{context or '(não informado)'}\n\n"
        f"TRANSCRIÇÃO DO VÍDEO:\n{transcript or '(sem fala detectada)'}"
    )
    client = get_client()
    with openai_errors("gerar os textos"):
        resp = client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {"name": "shorts_caption", "strict": True, "schema": SCHEMA},
            },
        )
    message = resp.choices[0].message
    if getattr(message, "refusal", None):
        raise JobError(f"A IA recusou o pedido: {message.refusal}")
    try:
        data = json.loads(message.content or "{}")
    except json.JSONDecodeError as exc:
        raise JobError("A IA devolveu uma resposta inválida. Tente novamente.") from exc

    titles = [
        {"angle": t.get("angle", ""), "title": str(t.get("title", "")).strip(), "reason": str(t.get("reason", "")).strip()}
        for t in data.get("titles", [])
        if str(t.get("title", "")).strip()
    ][:3]
    if not titles:
        raise JobError("A IA não gerou títulos. Tente novamente.")
    used = style if style != "auto" else data.get("style")
    if used not in STYLES or used == "auto":
        used = None
    return {
        "style": used,
        "style_label": STYLES[used][0] if used else None,
        "style_auto": style == "auto",
        "titles": titles,
        "description": str(data.get("description", "")).strip(),
        "hashtags": _normalize_hashtags(data.get("hashtags") or []),
    }


def _normalize_hashtags(tags: list[Any]) -> list[str]:
    out: list[str] = []
    for tag in tags:
        tag = re.sub(r"\s+", "", str(tag)).lstrip("#")
        if tag and f"#{tag}".lower() not in (t.lower() for t in out):
            out.append(f"#{tag}")
    return out[:6]
