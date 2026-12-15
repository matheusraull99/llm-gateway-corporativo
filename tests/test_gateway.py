import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import httpx
import pytest
from fastapi.testclient import TestClient

from gateway_llm import demo
from gateway_llm.api import Perfil, criar_app
from gateway_llm.busca import Documento, Indice
from gateway_llm.protecao import Mascara
from gateway_llm.provedores import PedidoRecusado, ProvedorCompativelOpenAI, ProvedorIndisponivel, Resposta
from gateway_llm.registro import Registro, TetoEstourado
from gateway_llm.roteador import Destino, Roteador, TodosIndisponiveis


class Falso:
    """Grava o que recebeu e devolve o que mandarem."""

    def __init__(self, texto="ok", erro=None):
        self.texto, self.erro, self.recebidas = texto, erro, []

    def completar(self, modelo, mensagens, max_tokens):
        self.recebidas.append(mensagens)
        if self.erro:
            raise self.erro
        return Resposta(self.texto, 10, 5)


DOCS = [
    Documento("A", "Férias", "pedir com 45 dias", frozenset({"todos"})),
    Documento("B", "Salários", "reajuste em março", frozenset({"financeiro"})),
]
EXTERNO = Destino("p", "ext", 1_000_000, 1_000_000)
INTERNO = Destino("q", "int", 0, 0, externo=False)


def montar(p=None, q=None, teto=10_000, rotas=None):
    registro = Registro()
    registro.criar_usuario("u", "chave-u", "comum", teto)
    registro.criar_usuario("f", "chave-f", "fin", teto)
    roteador = Roteador({"p": p or Falso(), "q": q or Falso()}, rotas or {"m": [EXTERNO, INTERNO], "x": [INTERNO]})
    perfis = {
        "comum": Perfil(frozenset({"m"}), frozenset({"todos"})),
        "fin": Perfil(frozenset({"m", "x"}), frozenset({"todos", "financeiro"}), admin=True),
    }
    return TestClient(criar_app(roteador, registro, Indice(DOCS), perfis), raise_server_exceptions=False), registro


def perguntar(api, pergunta="férias", chave="chave-u", modelo="m", **extra):
    corpo = {"modelo": modelo, "pergunta": pergunta, "max_tokens": 50, **extra}
    return api.post("/v1/chat", headers={"Authorization": f"Bearer {chave}"}, json=corpo)


# ---------- acesso


@pytest.mark.parametrize("cabecalho", [{}, {"Authorization": "Bearer errada"}, {"Authorization": "Basic chave-u"}])
def test_sem_chave_valida_e_401(cabecalho):
    api, _ = montar()
    assert api.get("/v1/uso", headers=cabecalho).status_code == 401


def test_modelo_proibido_e_inexistente_respondem_igual():
    api, _ = montar()
    proibido, inexistente = perguntar(api, modelo="x"), perguntar(api, modelo="nao-existe")
    assert proibido.status_code == inexistente.status_code == 403
    assert proibido.json() == inexistente.json()


def test_chave_nao_fica_em_texto_puro():
    _, registro = montar()
    assert "chave-u" not in str(registro._con.execute("SELECT * FROM usuario").fetchall())


def test_relatorio_geral_so_para_admin():
    api, _ = montar()
    perguntar(api)
    assert api.get("/v1/uso/todos", headers={"Authorization": "Bearer chave-u"}).status_code == 403
    geral = api.get("/v1/uso/todos", headers={"Authorization": "Bearer chave-f"})
    assert geral.json() == [{"usuario": "u", "chamadas": 1, "custo_microdolar": 15}]


# ---------- busca com permissão


def test_documento_proibido_nao_chega_ao_modelo():
    p = Falso()
    api, _ = montar(p)
    assert perguntar(api, "reajuste de salários").json()["fontes"] == []
    assert "reajuste em março" not in json.dumps(p.recebidas, ensure_ascii=False)
    assert perguntar(api, "reajuste de salários", "chave-f").json()["fontes"][0]["id"] == "B"


def test_documento_proibido_nao_altera_o_ranking():
    visiveis = [
        Documento("1", "ferias", "ferias coletivas", frozenset({"t"})),
        Documento("2", "ponto", "ponto e ferias", frozenset({"t"})),
        Documento("3", "ponto", "registro de ponto", frozenset({"t"})),
    ]
    ocultos = [Documento(f"s{i}", "ponto", "ponto " * 50, frozenset({"outro"})) for i in range(20)]
    grupos = frozenset({"t"})
    assert Indice(visiveis).buscar("ponto ferias", grupos) == Indice(visiveis + ocultos).buscar("ponto ferias", grupos)


def test_busca_ignora_acento_e_maiuscula():
    assert Indice(DOCS).buscar("FERIAS", frozenset({"todos"}))[0].id == "A"


# ---------- dado pessoal


def test_dado_pessoal_nao_sai_para_modelo_externo_e_volta_na_resposta():
    p = Falso("Certo, <CPF_1>")
    api, _ = montar(p)
    r = perguntar(api, "férias do CPF 123.456.789-09").json()
    assert "123.456.789-09" not in json.dumps(p.recebidas)
    assert r["resposta"] == "Certo, 123.456.789-09"
    assert r["dados_mascarados"] == 1


def test_modelo_interno_recebe_o_texto_original():
    q = Falso()
    api, _ = montar(q=q)
    r = perguntar(api, "CPF 123.456.789-09", "chave-f", "x").json()
    assert "123.456.789-09" in json.dumps(q.recebidas)
    assert r["dados_mascarados"] == 0


def test_mascara_repete_a_marca_para_o_mesmo_valor():
    m = Mascara()
    texto = "a@b.com, c@d.com e a@b.com; CNPJ 11.222.333/0001-81; (11) 98765-4321"
    assert m.aplicar(texto) == "<EMAIL_1>, <EMAIL_2> e <EMAIL_1>; CNPJ <CNPJ_1>; <TELEFONE_1>"
    assert m.restaurar(m.aplicar(texto)) == texto


def test_mascara_nao_mexe_em_numero_comum():
    assert Mascara().aplicar("pedido 12345, R$ 1.234,56 em 15/12/2026") == "pedido 12345, R$ 1.234,56 em 15/12/2026"


# ---------- custo


def test_custo_arredonda_para_cima():
    assert Destino("p", "m", 1, 1).custo(1, 1) == 1
    assert EXTERNO.custo(10, 5) == 15


def test_teto_barra_antes_de_chamar_o_modelo():
    p = Falso()
    api, registro = montar(p, teto=10)
    assert perguntar(api).status_code == 429
    assert p.recebidas == []
    assert registro.gasto("u") == 0


def test_cobra_o_custo_real_e_nao_a_reserva():
    api, registro = montar()
    assert perguntar(api).json()["custo_microdolar"] == 15
    assert registro.gasto("u") == 15


@pytest.mark.parametrize(
    ("erro", "status"), [(ProvedorIndisponivel("x"), 503), (PedidoRecusado("x"), 502), (RuntimeError("x"), 500)]
)
def test_falha_devolve_a_reserva(erro, status):
    api, registro = montar(Falso(erro=erro), rotas={"m": [EXTERNO]})
    assert perguntar(api).status_code == status
    assert registro.gasto("u") == 0


def test_pedidos_simultaneos_nao_furam_o_teto():
    registro = Registro()
    registro.criar_usuario("u", "c", "p", 100)
    usuario = registro.autenticar("c")

    def tentar(_):
        try:
            registro.reservar(usuario, "m", 10)
            return 1
        except TetoEstourado:
            return 0

    with ThreadPoolExecutor(16) as ex:
        assert sum(ex.map(tentar, range(50))) == 10


def test_teto_zera_na_virada_do_mes():
    registro = Registro()
    registro.criar_usuario("u", "c", "p", 10)
    usuario = registro.autenticar("c")
    registro.reservar(usuario, "m", 10, datetime(2026, 11, 30, tzinfo=UTC))
    registro.reservar(usuario, "m", 10, datetime(2026, 12, 1, tzinfo=UTC))
    with pytest.raises(TetoEstourado):
        registro.reservar(usuario, "m", 1, datetime(2026, 12, 2, tzinfo=UTC))


# ---------- roteamento


def test_cai_para_o_proximo_e_conta_o_que_houve():
    api, _ = montar(Falso(erro=ProvedorIndisponivel("HTTP 503")))
    r = perguntar(api).json()
    assert (r["modelo_usado"], r["tentativas_falhas"]) == ("int", ["ext: HTTP 503"])


def test_pedido_recusado_nao_tenta_outro_modelo():
    q = Falso()
    api, _ = montar(Falso(erro=PedidoRecusado("HTTP 400")), q)
    assert perguntar(api).status_code == 502
    assert q.recebidas == []


def test_disjuntor_abre_e_fecha_depois_do_tempo():
    agora = [0.0]
    p = Falso(erro=ProvedorIndisponivel("x"))
    r = Roteador({"p": p}, {"m": [EXTERNO]}, falhas_para_abrir=2, segundos_aberto=30, relogio=lambda: agora[0])

    def tentar():
        return r.completar("m", lambda d: [], 1)

    for _ in range(3):
        with pytest.raises(TodosIndisponiveis):
            tentar()
    assert len(p.recebidas) == 2  # a terceira nem chamou
    agora[0], p.erro = 31.0, None
    assert tentar()[0].texto == "ok"


# ---------- adaptador HTTP


def adaptador(resposta):
    return ProvedorCompativelOpenAI("http://modelo/v1/", "k", httpx.Client(transport=httpx.MockTransport(resposta)))


def test_adaptador_envia_e_le_o_formato():
    def servidor(req):
        assert str(req.url) == "http://modelo/v1/chat/completions"
        assert req.headers["authorization"] == "Bearer k"
        assert json.loads(req.content)["model"] == "m"
        uso = {"prompt_tokens": 3, "completion_tokens": 2}
        return httpx.Response(200, json={"choices": [{"message": {"content": "oi"}}], "usage": uso})

    assert adaptador(servidor).completar("m", [], 9) == Resposta("oi", 3, 2)


@pytest.mark.parametrize(
    ("status", "erro"),
    [(429, ProvedorIndisponivel), (500, ProvedorIndisponivel), (400, PedidoRecusado), (401, PedidoRecusado)],
)
def test_adaptador_traduz_erros(status, erro):
    with pytest.raises(erro):
        adaptador(lambda req: httpx.Response(status)).completar("m", [], 9)


def test_adaptador_trata_queda_de_rede_e_resposta_torta():
    def cai(req):
        raise httpx.ConnectError("x")

    for servidor in (cai, lambda req: httpx.Response(200, text="<html>"), lambda req: httpx.Response(200, json={})):
        with pytest.raises(ProvedorIndisponivel):
            adaptador(servidor).completar("m", [], 9)


def test_demo_roda(capsys):
    demo.main()
    saida = capsys.readouterr().out
    assert "HTTP 429" in saida and "HTTP 403" in saida and "modelo-interno" in saida
