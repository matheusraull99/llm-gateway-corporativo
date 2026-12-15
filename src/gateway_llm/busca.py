"""Busca BM25 em que a permissão é aplicada ANTES do ranking: documento proibido nem entra na conta."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

_VAZIAS = frozenset(
    [
        "a",
        "o",
        "as",
        "os",
        "de",
        "da",
        "do",
        "das",
        "dos",
        "e",
        "em",
        "no",
        "na",
        "nos",
        "nas",
        "um",
        "uma",
        "para",
        "por",
        "com",
        "que",
        "qual",
        "quais",
        "como",
        "se",
    ]
)


@dataclass(frozen=True)
class Documento:
    id: str
    titulo: str
    texto: str
    grupos: frozenset[str]


def termos(texto: str) -> list[str]:
    sem_acento = unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()
    return [t for t in re.findall(r"[a-z0-9]+", sem_acento) if t not in _VAZIAS]


class Indice:
    def __init__(self, documentos: list[Documento]):
        self._docs = [(d, Counter(termos(f"{d.titulo} {d.texto}"))) for d in documentos]

    def buscar(self, pergunta: str, grupos: frozenset[str], k: int = 3) -> list[Documento]:
        visiveis = [(d, c) for d, c in self._docs if d.grupos & grupos]
        if not visiveis:
            return []
        # Frequências calculadas só sobre o que o usuário pode ver. Com o índice inteiro, a nota de um documento
        # permitido mudaria conforme o conteúdo dos proibidos, e isso já seria vazamento.
        n = len(visiveis)
        media = sum(c.total() for _, c in visiveis) / n
        procurados = set(termos(pergunta))
        idf = {}
        for t in procurados:
            df = sum(1 for _, c in visiveis if t in c)
            idf[t] = math.log(1 + (n - df + 0.5) / (df + 0.5))

        def nota(c: Counter) -> float:
            base = 1.5 * (0.25 + 0.75 * c.total() / media)
            return sum(idf[t] * c[t] * 2.5 / (c[t] + base) for t in sorted(procurados) if t in c)

        notas = [(nota(c), d) for d, c in visiveis]
        return [d for s, d in sorted(notas, key=lambda x: (-x[0], x[1].id)) if s > 0][:k]
