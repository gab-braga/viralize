"""Cliente OpenAI compartilhado e tradução de erros para mensagens amigáveis."""

from contextlib import contextmanager
from typing import Iterator

import openai

from .config import OPENAI_API_KEY
from .jobs import JobError


def get_client() -> openai.OpenAI:
    if not OPENAI_API_KEY:
        raise JobError("Configure OPENAI_API_KEY no arquivo .env e reinicie o servidor.")
    return openai.OpenAI(api_key=OPENAI_API_KEY, max_retries=3, timeout=600)


@contextmanager
def openai_errors(action: str) -> Iterator[None]:
    """Converte exceções da OpenAI em JobError com mensagem clara."""
    try:
        yield
    except openai.AuthenticationError as exc:
        raise JobError("Chave da OpenAI inválida. Confira OPENAI_API_KEY no .env.") from exc
    except openai.PermissionDeniedError as exc:
        raise JobError(f"Sua conta OpenAI não tem acesso a este recurso ({action}).") from exc
    except openai.NotFoundError as exc:
        raise JobError(f"Modelo da OpenAI não encontrado ({action}). Confira o nome no .env.") from exc
    except openai.RateLimitError as exc:
        raise JobError("Limite de uso ou saldo da OpenAI esgotado. Verifique sua conta e tente de novo.") from exc
    except openai.APIConnectionError as exc:
        raise JobError("Não foi possível conectar à OpenAI. Verifique sua internet.") from exc
    except openai.APIError as exc:
        raise JobError(f"Erro da OpenAI ao {action}: {exc}") from exc
