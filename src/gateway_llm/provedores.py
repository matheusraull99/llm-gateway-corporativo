"""Provedores de modelo atrás de uma interface única. A aplicação nunca importa SDK de fornecedor."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import httpx

Mensagem = dict[str, str]


class ProvedorIndisponivel(Exception):
    """Falha temporária (rede, 429, 5xx): o roteador pode tentar o próximo da fila."""


class PedidoRecusado(Exception):
    """O provedor recusou o pedido (4xx): repetir em outro modelo só esconderia o erro."""


@dataclass(frozen=True)
class Resposta:
    texto: str
    tokens_entrada: int
    tokens_saida: int


class Provedor(Protocol):
    def completar(self, modelo: str, mensagens: list[Mensagem], max_tokens: int) -> Resposta: ...


def estimar_tokens(texto: str) -> int:
    """Estimativa conservadora (3 caracteres por token), usada só para reservar orçamento antes da chamada."""
    return max(1, -(-len(texto) // 3))


class ProvedorSimulado:
    """Determinístico e sem rede: devolve o primeiro trecho do contexto. Serve para demo e teste."""

    def completar(self, modelo: str, mensagens: list[Mensagem], max_tokens: int) -> Resposta:
        sistema = next((m["content"] for m in mensagens if m["role"] == "system"), "")
        trechos = [linha for linha in sistema.splitlines() if linha.startswith("[")]
        texto = f"({modelo}) Segundo {trechos[0]}" if trechos else f"({modelo}) Não encontrei isso nos documentos."
        texto = texto[: max_tokens * 3]
        return Resposta(texto, sum(estimar_tokens(m["content"]) for m in mensagens), estimar_tokens(texto))


class ProvedorCompativelOpenAI:
    """Fala o formato /chat/completions, que Ollama, vLLM e vários fornecedores expõem."""

    def __init__(self, base_url: str, chave: str | None = None, cliente: httpx.Client | None = None):
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._cabecalhos = {"Authorization": f"Bearer {chave}"} if chave else {}
        self._cliente = cliente or httpx.Client(timeout=60)

    def completar(self, modelo: str, mensagens: list[Mensagem], max_tokens: int) -> Resposta:
        corpo = {"model": modelo, "messages": mensagens, "max_tokens": max_tokens}
        try:
            r = self._cliente.post(self._url, json=corpo, headers=self._cabecalhos)
        except httpx.TransportError as e:
            raise ProvedorIndisponivel(type(e).__name__) from e
        if r.status_code == 429 or r.status_code >= 500:
            raise ProvedorIndisponivel(f"HTTP {r.status_code}")
        if r.status_code >= 400:
            raise PedidoRecusado(f"HTTP {r.status_code}")
        try:
            dados = r.json()
            texto = dados["choices"][0]["message"]["content"] or ""
            uso = dados["usage"]
            return Resposta(texto, int(uso["prompt_tokens"]), int(uso["completion_tokens"]))
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise ProvedorIndisponivel("resposta fora do formato esperado") from e
