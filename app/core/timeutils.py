"""Conversão entre segundos e textos de tempo (ss, mm:ss, hh:mm:ss)."""

from .jobs import JobError


def parse_timestamp(value: str | float | int | None) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = value.strip().replace(",", ".")
    if not text:
        return None
    parts = text.split(":")
    if len(parts) > 3:
        raise JobError(f"Tempo inválido: “{value}”. Use hh:mm:ss.")
    try:
        nums = [float(p) for p in parts]
    except ValueError as exc:
        raise JobError(f"Tempo inválido: “{value}”. Use hh:mm:ss.") from exc
    if any(n < 0 for n in nums) or any(n >= 60 for n in nums[1:]):
        raise JobError(f"Tempo inválido: “{value}”.")
    seconds = 0.0
    for n in nums:
        seconds = seconds * 60 + n
    return seconds


def format_timestamp(seconds: float, sep: str = ":") -> str:
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}{sep}{m:02d}{sep}{s:02d}"
