"""Mascaramento de dado pessoal antes de o texto sair para um modelo externo, e restauração na volta."""

from __future__ import annotations

import re

_PADROES = (
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("CNPJ", re.compile(r"(?<!\d)\d{2}\.?\d{3}\.?\d{3}/\d{4}-?\d{2}(?!\d)")),
    ("CPF", re.compile(r"(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)")),
    ("TELEFONE", re.compile(r"(?<!\d)(?:\+?55\s?)?\(?\d{2}\)?\s?9?\d{4}-\d{4}(?!\d)")),
)


class Mascara:
    """O mesmo valor vira sempre a mesma marca, para o modelo ainda conseguir relacionar as menções."""

    def __init__(self) -> None:
        self._marcas: dict[str, str] = {}

    def aplicar(self, texto: str) -> str:
        for tipo, padrao in _PADROES:
            texto = padrao.sub(lambda m, t=tipo: self._marcar(t, m.group()), texto)
        return texto

    def _marcar(self, tipo: str, valor: str) -> str:
        if valor not in self._marcas:
            numero = sum(1 for m in self._marcas.values() if m.startswith(f"<{tipo}_")) + 1
            self._marcas[valor] = f"<{tipo}_{numero}>"
        return self._marcas[valor]

    def restaurar(self, texto: str) -> str:
        for valor, marca in self._marcas.items():
            texto = texto.replace(marca, valor)
        return texto

    @property
    def total(self) -> int:
        return len(self._marcas)
