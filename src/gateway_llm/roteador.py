"""Apelido → fila de modelos, com fallback e disjuntor por destino."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from .provedores import Mensagem, Provedor, ProvedorIndisponivel, Resposta


@dataclass(frozen=True)
class Destino:
    provedor: str
    modelo: str
    # Preço em microdólares por milhão de tokens: inteiro, para a soma do mês fechar sem erro de ponto flutuante.
    preco_entrada: int
    preco_saida: int
    externo: bool = True  # False = roda na infraestrutura da empresa, o dado não sai

    def custo(self, entrada: int, saida: int) -> int:
        """Custo em microdólares, arredondado para cima."""
        return -(-(entrada * self.preco_entrada + saida * self.preco_saida) // 1_000_000)


class TodosIndisponiveis(Exception):
    def __init__(self, tentativas: list[str]):
        super().__init__("; ".join(tentativas))
        self.tentativas = tentativas


@dataclass
class _Estado:
    falhas: int = 0
    aberto_ate: float = 0.0


@dataclass
class Roteador:
    provedores: dict[str, Provedor]
    rotas: dict[str, list[Destino]]
    falhas_para_abrir: int = 3
    segundos_aberto: float = 30.0
    relogio: Callable[[], float] = time.monotonic
    _estados: dict[Destino, _Estado] = field(default_factory=dict)

    def completar(
        self, apelido: str, preparar: Callable[[Destino], list[Mensagem]], max_tokens: int
    ) -> tuple[Resposta, Destino, list[str]]:
        """Tenta cada destino na ordem. `preparar` monta as mensagens conforme o destino (externo ou interno)."""
        tentativas: list[str] = []
        for destino in self.rotas[apelido]:
            estado = self._estados.setdefault(destino, _Estado())
            if self.relogio() < estado.aberto_ate:
                tentativas.append(f"{destino.modelo}: disjuntor aberto")
                continue
            try:
                resposta = self.provedores[destino.provedor].completar(destino.modelo, preparar(destino), max_tokens)
            except ProvedorIndisponivel as e:
                estado.falhas += 1
                if estado.falhas >= self.falhas_para_abrir:
                    estado.aberto_ate = self.relogio() + self.segundos_aberto
                tentativas.append(f"{destino.modelo}: {e}")
                continue
            estado.falhas = 0
            return resposta, destino, tentativas
        raise TodosIndisponiveis(tentativas)
