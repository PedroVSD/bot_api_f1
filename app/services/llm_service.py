"""
Reescrita da mensagem por LLM: Ollama Cloud e/ou Google Gemini.

LLM_PROVIDER define a ordem de tentativa (ex: "gemini,ollama"). Quem não tem chave é pulado;
se todas falharem, a mensagem bruta segue como está.
"""

import logging

import httpx

from app.core.config import get_settings

log = logging.getLogger(__name__)

TIMEOUT = 60.0
INSTRUCTION = (
    "\n\nReescreva a mensagem acima em PT-BR, de forma atraente para envio por e-mail/Telegram. "
    "Mantenha factual. Se resultados estiverem vazios, destaque os horários."
)


async def _post(url: str, headers: dict, payload: dict) -> dict:
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        resp = await client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        return resp.json()


class OllamaClient:
    """https://ollama.com/docs/api"""

    def __init__(self) -> None:
        s = get_settings()
        self.api_key = s.ollama_api_key
        self.model = s.ollama_model
        base = s.ollama_base_url.rstrip("/").removesuffix("/api/chat").removesuffix("/api")
        self.url = f"{base}/api/chat"

    async def generate(self, system: str, prompt: str) -> str:
        data = await _post(
            self.url,
            {"Authorization": f"Bearer {self.api_key}"},
            {
                "model": self.model,
                "stream": False,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            },
        )
        return data["message"]["content"]


class GeminiClient:
    """https://ai.google.dev/gemini-api/docs/text-generation (Interactions API)"""

    def __init__(self) -> None:
        s = get_settings()
        self.api_key = s.gemini_api_key
        self.model = s.gemini_model
        self.url = f"{s.gemini_base_url.rstrip('/')}/interactions"

    async def generate(self, system: str, prompt: str) -> str:
        data = await _post(
            self.url,
            {"x-goog-api-key": self.api_key or "", "Api-Revision": "2026-05-20"},
            # store=False: não guarda a conversa no Google, já que cada mensagem é independente
            {"model": self.model, "system_instruction": system, "input": prompt, "store": False},
        )
        if data.get("status", "completed") != "completed":
            raise ValueError(f"resposta com status {data['status']}")
        return "".join(
            part.get("text", "")
            for step in data.get("steps", [])
            if step.get("type") == "model_output"
            for part in step.get("content", [])
            if part.get("type") == "text"
        )


CLIENTS = {"ollama": OllamaClient, "gemini": GeminiClient}


def configured_clients() -> list[OllamaClient | GeminiClient]:
    """Clientes com chave, na ordem de LLM_PROVIDER."""
    clients = []
    for name in (n.strip() for n in get_settings().llm_provider.lower().split(",")):
        if name not in CLIENTS:
            log.warning("LLM_PROVIDER: '%s' ignorado. Opções: %s", name, ", ".join(CLIENTS))
            continue
        client = CLIENTS[name]()
        if client.api_key:
            clients.append(client)
    return clients


async def enhance(raw_message: str) -> tuple[str, str | None]:
    """Retorna (mensagem, modelo usado). Modelo None = nenhuma LLM respondeu e a mensagem é a original."""
    system = get_settings().llm_system_prompt
    for client in configured_clients():
        try:
            text = (await client.generate(system, raw_message + INSTRUCTION)).strip()
            if text:
                return text, client.model
            log.warning("LLM %s devolveu texto vazio", client.model)
        except httpx.HTTPStatusError as e:
            log.warning("LLM %s falhou: HTTP %s %s", client.model, e.response.status_code, e.response.text[:200])
        except Exception as e:
            log.warning("LLM %s falhou: %r", client.model, e)
    return raw_message, None
