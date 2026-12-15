"""Empresa fictícia para demonstração. `python -m gateway_llm.demo` roda um roteiro inteiro sem chave nem rede."""

from __future__ import annotations

import sys

from fastapi import FastAPI
from fastapi.testclient import TestClient

from .api import Perfil, criar_app
from .busca import Documento, Indice
from .provedores import ProvedorIndisponivel, ProvedorSimulado
from .registro import Registro
from .roteador import Destino, Roteador

DOCUMENTOS = [
    Documento(
        "RH-01",
        "Política de férias",
        "As férias devem ser pedidas com 45 dias de antecedência. Dúvidas: rh@empresa.example",
        frozenset({"todos"}),
    ),
    Documento(
        "TI-07", "Reset de senha", "A senha da rede é trocada no portal interno, com o celular.", frozenset({"todos"})
    ),
    Documento(
        "FIN-03",
        "Faixas salariais",
        "O reajuste das faixas salariais de 2027 está previsto para março.",
        frozenset({"financeiro"}),
    ),
]
PERFIS = {
    "colaborador": Perfil(frozenset({"rapido"}), frozenset({"todos"})),
    "financeiro": Perfil(frozenset({"rapido", "avancado"}), frozenset({"todos", "financeiro"})),
    "admin": Perfil(frozenset({"rapido", "avancado"}), frozenset({"todos"}), admin=True),
}


class ProvedorForaDoAr:
    def completar(self, modelo, mensagens, max_tokens):
        raise ProvedorIndisponivel("HTTP 503")


def montar() -> FastAPI:
    roteador = Roteador(
        provedores={"simulado": ProvedorSimulado(), "fora": ProvedorForaDoAr()},
        rotas={
            # Preços fictícios.
            "rapido": [Destino("simulado", "modelo-pequeno", 200_000, 800_000)],
            "avancado": [
                Destino("fora", "modelo-grande", 3_000_000, 15_000_000),
                Destino("simulado", "modelo-interno", 0, 0, externo=False),
            ],
        },
    )
    registro = Registro()
    registro.criar_usuario("ana", "demo-ana", "colaborador", 5_000)
    registro.criar_usuario("bruno", "demo-bruno", "financeiro", 50_000)
    registro.criar_usuario("carla", "demo-carla", "admin", 50_000)
    registro.criar_usuario("davi", "demo-davi", "colaborador", 100)
    return criar_app(roteador, registro, Indice(DOCUMENTOS), PERFIS)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    api = TestClient(montar())

    def perguntar(quem: str, modelo: str, pergunta: str) -> None:
        r = api.post(
            "/v1/chat",
            headers={"Authorization": f"Bearer demo-{quem}"},
            json={"modelo": modelo, "pergunta": pergunta},
        )
        print(f"\n> {quem} → {modelo}: {pergunta}\n  HTTP {r.status_code}")
        for campo, valor in r.json().items():
            print(f"  {campo}: {valor}")

    perguntar("ana", "rapido", "Com quanta antecedência peço férias? Meu CPF é 123.456.789-09")
    perguntar("ana", "rapido", "Quando sai o reajuste das faixas salariais?")
    perguntar("bruno", "avancado", "Quando sai o reajuste das faixas salariais?")
    perguntar("ana", "avancado", "Como troco a senha?")
    perguntar("davi", "rapido", "Como troco a senha da rede?")
    print("\n> carla consulta o custo por usuário")
    print(" ", api.get("/v1/uso/todos", headers={"Authorization": "Bearer demo-carla"}).json())


if __name__ == "__main__":
    main()
