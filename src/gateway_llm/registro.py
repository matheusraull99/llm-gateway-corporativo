"""Usuários, chaves e consumo em SQLite. O teto é reservado antes da chamada e acertado depois."""

from __future__ import annotations

import hashlib
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS usuario (
    id TEXT PRIMARY KEY, chave_hash TEXT NOT NULL UNIQUE, perfil TEXT NOT NULL, teto_microdolar INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS consumo (
    id INTEGER PRIMARY KEY, usuario TEXT NOT NULL REFERENCES usuario(id), mes TEXT NOT NULL, quando TEXT NOT NULL,
    apelido TEXT NOT NULL, modelo TEXT, tokens_entrada INTEGER, tokens_saida INTEGER,
    custo_microdolar INTEGER NOT NULL, estado TEXT NOT NULL CHECK (estado IN ('reservado', 'fechado'))
);
CREATE INDEX IF NOT EXISTS ix_consumo ON consumo (usuario, mes);
"""


class TetoEstourado(Exception):
    pass


@dataclass(frozen=True)
class Usuario:
    id: str
    perfil: str
    teto_microdolar: int


def _hash(chave: str) -> str:
    return hashlib.sha256(chave.encode()).hexdigest()


class Registro:
    def __init__(self, caminho: str = ":memory:"):
        self._con = sqlite3.connect(caminho, check_same_thread=False, isolation_level=None)
        self._con.executescript(_ESQUEMA)
        self._trava = threading.Lock()

    def criar_usuario(self, id: str, chave: str, perfil: str, teto_microdolar: int) -> None:
        with self._trava:
            self._con.execute("INSERT INTO usuario VALUES (?,?,?,?)", (id, _hash(chave), perfil, teto_microdolar))

    def autenticar(self, chave: str) -> Usuario | None:
        with self._trava:
            linha = self._con.execute(
                "SELECT id, perfil, teto_microdolar FROM usuario WHERE chave_hash = ?", (_hash(chave),)
            ).fetchone()
        return Usuario(*linha) if linha else None

    def reservar(self, usuario: Usuario, apelido: str, pior_custo: int, agora: datetime | None = None) -> int:
        """Reserva o pior custo possível. Somar e gravar sob a mesma trava impede dois pedidos de furarem o teto."""
        agora = agora or datetime.now(UTC)
        mes = f"{agora:%Y-%m}"
        with self._trava:
            gasto = self._gasto(usuario.id, mes)
            if gasto + pior_custo > usuario.teto_microdolar:
                raise TetoEstourado(f"gasto {gasto} + até {pior_custo} passa do teto {usuario.teto_microdolar}")
            return self._con.execute(
                "INSERT INTO consumo (usuario, mes, quando, apelido, custo_microdolar, estado)"
                " VALUES (?,?,?,?,?,'reservado')",
                (usuario.id, mes, agora.isoformat(), apelido, pior_custo),
            ).lastrowid

    def fechar(self, reserva: int, modelo: str, entrada: int, saida: int, custo: int) -> None:
        with self._trava:
            self._con.execute(
                "UPDATE consumo SET modelo=?, tokens_entrada=?, tokens_saida=?, custo_microdolar=?, estado='fechado'"
                " WHERE id=?",
                (modelo, entrada, saida, custo, reserva),
            )

    def cancelar(self, reserva: int) -> None:
        with self._trava:
            self._con.execute("DELETE FROM consumo WHERE id=? AND estado='reservado'", (reserva,))

    def _gasto(self, usuario: str, mes: str) -> int:
        sql = "SELECT COALESCE(SUM(custo_microdolar), 0) FROM consumo WHERE usuario=? AND mes=?"
        return self._con.execute(sql, (usuario, mes)).fetchone()[0]

    def gasto(self, usuario: str, mes: str | None = None) -> int:
        with self._trava:
            return self._gasto(usuario, mes or f"{datetime.now(UTC):%Y-%m}")

    def por_usuario(self, mes: str | None = None) -> list[dict]:
        with self._trava:
            linhas = self._con.execute(
                "SELECT usuario, COUNT(*), SUM(custo_microdolar) FROM consumo WHERE mes=? GROUP BY usuario"
                " ORDER BY 3 DESC, 1",
                (mes or f"{datetime.now(UTC):%Y-%m}",),
            ).fetchall()
        return [{"usuario": u, "chamadas": n, "custo_microdolar": c} for u, n, c in linhas]
