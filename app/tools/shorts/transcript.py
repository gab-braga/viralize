"""Transcrição a partir das legendas do próprio YouTube (manuais ou automáticas)."""

import json
import re
from dataclasses import asdict, dataclass
from typing import Any

import yt_dlp

from app.core.jobs import JobError

SENTENCE_END = re.compile(r"[.!?…]['\")\]]*$")
MAX_GAP = 0.8  # pausa (s) que fecha um segmento
MAX_SEGMENT = 4.0  # duração máxima (s) de um segmento sem pontuação (legenda automática)
MAX_SEGMENT_PUNCTUATED = 12.0


@dataclass
class Segment:
    start: float
    end: float
    text: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Transcript:
    segments: list[Segment]
    language: str | None
    source: str  # "manual" | "automática"


def _matches(key: str, lang: str) -> bool:
    return key == lang or key.startswith(f"{lang}-")


def choose_track(info: dict[str, Any]) -> tuple[str, list[dict[str, Any]], str, str]:
    """Escolhe a melhor faixa de legenda no idioma original do vídeo.

    Prioridade: legenda manual no idioma original > automática original (`<lang>-orig`).
    Retorna (chave, formatos, idioma, fonte).
    """
    manual = {k: v for k, v in (info.get("subtitles") or {}).items() if k != "live_chat" and v}
    auto = {k: v for k, v in (info.get("automatic_captions") or {}).items() if v}

    orig_auto = next((k for k in auto if k.endswith("-orig")), None)
    lang = info.get("language") or (orig_auto[: -len("-orig")] if orig_auto else None)

    if lang:
        key = next((k for k in manual if _matches(k, lang)), None)
        if key:
            return key, manual[key], lang, "manual"
        for key in (f"{lang}-orig", lang):
            if key in auto:
                return key, auto[key], lang, "automática"
    if orig_auto:
        return orig_auto, auto[orig_auto], lang or orig_auto[: -len("-orig")], "automática"
    if len(manual) == 1:  # idioma desconhecido, mas só existe uma legenda
        key = next(iter(manual))
        return key, manual[key], key, "manual"
    raise JobError(
        "Este vídeo não tem legendas no YouTube (nem automáticas), então não é possível gerar os cortes. "
        "Em vídeos recém-publicados a legenda automática pode levar algumas horas para aparecer."
    )


def fetch_transcript(ydl: yt_dlp.YoutubeDL, info: dict[str, Any]) -> Transcript:
    key, formats, lang, source = choose_track(info)
    fmt = next((f for f in formats if f.get("ext") == "json3"), None)
    if not fmt:
        raise JobError(f"A legenda “{key}” não está disponível no formato esperado (json3).")
    try:
        raw = ydl.urlopen(fmt["url"]).read().decode("utf-8")
        data = json.loads(raw)
    except Exception as exc:  # noqa: BLE001 - rede/parse
        raise JobError(f"Não foi possível baixar a legenda do YouTube: {exc}") from exc

    segments = build_segments(parse_json3(data))
    if not segments:
        raise JobError("A legenda do vídeo está vazia; não há o que analisar.")
    return Transcript(segments=segments, language=lang, source=source)


def parse_json3(data: dict[str, Any]) -> list[Segment]:
    """Converte os eventos json3 em falas com início/fim reais.

    Legenda automática traz o horário de cada palavra (`tOffsetMs`): vira uma fala por palavra.
    Legenda manual traz linhas inteiras: vira uma fala por linha.
    """
    events = [
        e for e in data.get("events", [])
        if e.get("segs") and "".join(s.get("utf8", "") for s in e["segs"]).strip()
    ]
    cues: list[Segment] = []
    for i, ev in enumerate(events):
        start = ev.get("tStartMs", 0) / 1000
        end = start + ev.get("dDurationMs", 0) / 1000
        # As linhas ficam na tela sobrepostas; a fala termina quando a próxima começa.
        if i + 1 < len(events):
            nxt = events[i + 1].get("tStartMs", 0) / 1000
            if start < nxt < end:
                end = nxt

        segs = ev["segs"]
        if len(segs) > 1 and any("tOffsetMs" in s for s in segs):
            words = [(start + s.get("tOffsetMs", 0) / 1000, s.get("utf8", "").strip()) for s in segs]
            words = [(t, w) for t, w in words if w]
            for j, (w_start, word) in enumerate(words):
                w_end = words[j + 1][0] if j + 1 < len(words) else end
                cues.append(Segment(round(w_start, 2), round(max(w_end, w_start), 2), word))
        else:
            text = " ".join("".join(s.get("utf8", "") for s in segs).split())
            cues.append(Segment(round(start, 2), round(end, 2), text))
    return cues


def build_segments(cues: list[Segment]) -> list[Segment]:
    """Agrupa falas curtas em segmentos: fecha em fim de frase, pausa ou duração máxima."""
    if not cues:
        return []
    punctuated = sum(bool(SENTENCE_END.search(c.text)) for c in cues) > len(cues) * 0.2
    max_len = MAX_SEGMENT_PUNCTUATED if punctuated else MAX_SEGMENT

    segments: list[Segment] = []
    current: Segment | None = None
    for i, cue in enumerate(cues):
        if current is None:
            current = Segment(cue.start, cue.end, cue.text)
        else:
            current.end = cue.end
            current.text = f"{current.text} {cue.text}"
        nxt = cues[i + 1] if i + 1 < len(cues) else None
        close = (
            nxt is None
            or bool(SENTENCE_END.search(current.text))
            or nxt.start - cue.end > MAX_GAP
            or current.end - current.start >= max_len
        )
        if close:
            segments.append(current)
            current = None
    return segments
