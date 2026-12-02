"""Escolha dos melhores trechos com IA e ajuste fino dos tempos."""

import json
import re
from typing import Any

from app.core.ai import get_client, openai_errors
from app.core.config import OPENAI_MODEL
from app.core.jobs import JobError
from app.core.timeutils import format_timestamp

from .transcript import Segment

SYSTEM_PROMPT = """\
Você é um editor especialista em YouTube Shorts. Recebe a transcrição de um vídeo longo, \
com o horário de cada fala, e escolhe os trechos com maior potencial de viralizar como Shorts \
independentes. O corte é feito exatamente nos horários que você indicar, sem nenhuma edição: \
o espectador verá apenas aquele trecho.

COMO O ALGORITMO DOS SHORTS AVALIA UM VÍDEO (use como critério):
- Não há clique nem thumbnail: os primeiros 2 segundos SÃO a thumbnail. Se não fisgar \
imediatamente, a pessoa desliza (meta: >70% ficam após 2s).
- A métrica mais importante é assistir até o final (meta: >65%). O trecho precisa prender \
do primeiro ao último segundo.
- Reassistir e clicar no perfil depois são sinais fortes: finais secos e abertos, que deixam \
"quero mais", ajudam.

UM BOM CORTE:
1. Começa com uma frase impossível de ignorar: afirmação forte, polêmica, pergunta intrigante, \
número/resultado surpreendente, conflito ou o ápice de uma história. Começa direto no tema.
2. Faz sentido sozinho: quem nunca viu o vídeo entende sem contexto anterior.
3. Tem tensão que se sustenta ou cresce; ritmo rápido, sem trechos mortos.
4. Termina em uma frase completa, de forma seca, no auge ou com final aberto; nunca no meio de \
uma ideia e nunca em despedidas.

EVITE TRECHOS QUE:
- começam com apresentação, saudação, vinheta, "então...", "como eu ia dizendo";
- gastam muito tempo com contexto antes do impacto ("agora eu vou fazer tal coisa...");
- dependem de algo que foi dito antes para fazer sentido;
- têm pausas longas, silêncio no início ou assunto morno sem tensão;
- são patrocínio, chamadas para se inscrever ou encerramentos.

SOBRE A TRANSCRIÇÃO:
- Vem das legendas do YouTube. Se for legenda automática, pode não ter pontuação e ter \
pequenos erros de reconhecimento: deduza onde as frases começam e terminam pelo sentido.
- Marcações como [Música], [Aplausos], [Risos], (Laughter), (Applause) indicam reações reais \
do público: são um sinal forte de momento de impacto. Prefira cortes que incluam a reação \
(começando antes da piada/revelação e terminando logo depois do riso ou aplauso).

REGRAS DE TEMPO (obrigatórias):
- Cada linha da transcrição tem o formato [início-fim] texto, em segundos.
- "start" deve ser exatamente o início de uma linha; "end" deve ser exatamente o fim de uma linha.
- A duração (end - start) deve respeitar os limites mínimo e máximo informados.
- Os trechos não podem se sobrepor.

NOTA VIRAL (score 0–100): estime honestamente a força do gancho, a retenção até o fim, a \
autonomia do trecho e a vontade de reassistir/compartilhar. 90+ só para momentos excepcionais.

TEXTOS:
- "title": título curto e chamativo para o Short (até 70 caracteres), no idioma do vídeo, sem clickbait enganoso.
- "description": 1 a 3 frases para a descrição do Short, no idioma do vídeo.
- "hashtags": 3 a 6 hashtags relevantes no idioma do vídeo, incluindo #shorts.
- "hook": a frase de abertura do trecho, copiada da transcrição.
- "reason": em português, explique em 1–2 frases por que o trecho tem potencial (gancho, tensão, final).
"""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["clips"],
    "properties": {
        "clips": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["start", "end", "hook", "title", "description", "hashtags", "score", "reason"],
                "properties": {
                    "start": {"type": "number"},
                    "end": {"type": "number"},
                    "hook": {"type": "string"},
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "hashtags": {"type": "array", "items": {"type": "string"}},
                    "score": {"type": "integer"},
                    "reason": {"type": "string"},
                },
            },
        }
    },
}

PAD_BEFORE = 0.15  # folga para não cortar o início da primeira palavra
PAD_AFTER = 0.35  # e o fim da última
MAX_OVERLAP = 2.0  # segundos de sobreposição tolerados entre cortes


def build_transcript(segments: list[Segment]) -> str:
    return "\n".join(f"[{s.start:.1f}-{s.end:.1f}] {s.text}" for s in segments)


def find_clips(
    segments: list[Segment],
    *,
    duration: float,
    count: int,
    min_duration: int,
    max_duration: int,
    title: str,
    language: str | None,
    source: str,
) -> list[dict[str, Any]]:
    candidates = count + max(2, count // 2)  # pede extras para sobrar após a validação
    user_prompt = (
        f"Título do vídeo: {title}\n"
        f"Duração total: {format_timestamp(duration)} ({duration:.0f}s)\n"
        f"Idioma: {language or 'desconhecido'}\n"
        f"Transcrição: legenda {source} do YouTube\n\n"
        f"Encontre os {candidates} melhores trechos, ordenados do mais forte para o mais fraco.\n"
        f"Duração de cada trecho: mínimo {min_duration}s, máximo {max_duration}s.\n\n"
        f"TRANSCRIÇÃO:\n{build_transcript(segments)}"
    )

    client = get_client()
    with openai_errors("analisar a transcrição"):
        resp = client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {"name": "shorts_clips", "strict": True, "schema": SCHEMA},
            },
        )
    message = resp.choices[0].message
    if getattr(message, "refusal", None):
        raise JobError(f"A IA recusou a análise: {message.refusal}")
    try:
        raw = json.loads(message.content or "{}").get("clips", [])
    except json.JSONDecodeError as exc:
        raise JobError("A IA devolveu uma resposta inválida. Tente novamente.") from exc

    return refine_clips(raw, segments, duration=duration, count=count,
                        min_duration=min_duration, max_duration=max_duration)


def _closest(values: list[float], target: float) -> float:
    return min(values, key=lambda v: abs(v - target))


def refine_clips(
    raw: list[dict[str, Any]],
    segments: list[Segment],
    *,
    duration: float,
    count: int,
    min_duration: float,
    max_duration: float,
) -> list[dict[str, Any]]:
    """Encaixa os cortes nos limites das falas, impõe a duração e remove sobreposições."""
    starts = [s.start for s in segments]
    ends = [s.end for s in segments]
    min_d = min(min_duration, duration)
    refined = []

    for clip in raw:
        try:
            start, end = float(clip["start"]), float(clip["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (0 <= start < duration) or end <= start:
            continue

        start = _closest(starts, start)
        later_ends = [e for e in ends if e > start]
        if not later_ends:
            continue
        end = _closest(later_ends, min(end, duration))

        if end - start > max_duration:
            fits = [e for e in later_ends if e - start <= max_duration]
            end = max(fits) if fits and max(fits) - start >= min_d else start + max_duration
        if end - start < min_d:
            longer = [e for e in later_ends if min_d <= e - start <= max_duration]
            end = min(longer) if longer else min(start + min_d, duration)
            if end - start < min_d:
                start = max(0.0, end - min_d)

        start = max(0.0, start - PAD_BEFORE)
        end = min(duration, end + PAD_AFTER, start + max_duration)

        refined.append({
            "start": round(start, 2),
            "end": round(end, 2),
            "hook": str(clip.get("hook", "")).strip(),
            "title": str(clip.get("title", "")).strip(),
            "description": str(clip.get("description", "")).strip(),
            "hashtags": _normalize_hashtags(clip.get("hashtags") or []),
            "score": max(0, min(100, int(clip.get("score") or 0))),
            "reason": str(clip.get("reason", "")).strip(),
        })

    refined.sort(key=lambda c: c["score"], reverse=True)
    chosen: list[dict[str, Any]] = []
    for clip in refined:
        overlaps = (min(clip["end"], c["end"]) - max(clip["start"], c["start"]) for c in chosen)
        if any(o > MAX_OVERLAP for o in overlaps):
            continue
        chosen.append(clip)
        if len(chosen) == count:
            break
    return chosen


def _normalize_hashtags(tags: list[Any]) -> list[str]:
    out: list[str] = []
    for tag in tags:
        tag = re.sub(r"\s+", "", str(tag)).lstrip("#")
        if tag and f"#{tag}".lower() not in (t.lower() for t in out):
            out.append(f"#{tag}")
    return out[:6]
