# llm-gateway-corporativo

**Uma API entre os sistemas da empresa e os modelos de linguagem: troca o modelo sem mexer na aplicação, respeita quem pode ver cada documento e segura o gasto de cada pessoa.**

## O que faz

- **Modelo por apelido.** A aplicação pede `rapido` ou `avancado`. O gateway escolhe o modelo e passa para o próximo se o primeiro cair, com disjuntor para não insistir em quem está fora do ar.
- **Acesso por perfil.** Cada perfil tem seus modelos e seus grupos de documentos.
- **RAG com permissão por documento.** Busca BM25 com citação da fonte.
- **Dado pessoal não sai.** E-mail, CPF, CNPJ e telefone viram marcas antes de ir para um modelo externo e voltam ao normal na resposta. Modelo interno recebe o texto original.
- **Teto mensal por usuário.** O pedido que pode estourar o teto é barrado antes de chamar o modelo.

```mermaid
flowchart LR
    A[Aplicação] -->|chave| B[Perfil]
    B --> C[Busca só no que<br/>o perfil pode ver]
    C --> D[Reserva o<br/>pior custo]
    D --> E{Destino}
    E -->|externo, mascarado| F[Modelo 1]
    E -->|se cair| G[Modelo 2, interno]
    F & G --> H[Acerta o custo real<br/>e responde com fontes]
```

## Usar

A demo roda sem chave e sem rede, com um provedor simulado ([saída completa](docs/demo.txt)):

```bash
pip install -e ".[dev]"
python -m gateway_llm.demo
```

Para subir a API de demonstração em `http://localhost:8000/docs`:

```bash
pip install -e ".[servidor]"
uvicorn gateway_llm.demo:montar --factory
```

Para usar um modelo de verdade, troque o provedor simulado por `ProvedorCompativelOpenAI("http://localhost:11434/v1")`, que fala o formato `/chat/completions` de servidores como Ollama e vLLM.

## Decisões

- **A permissão vem antes do ranking.** Filtrar depois de buscar deixa rastro: a nota de um documento permitido mudaria conforme o conteúdo dos proibidos. Há um teste só para isso.
- **Modelo proibido e modelo inexistente dão a mesma resposta.** Quem não tem acesso não descobre o que existe.
- **O teto reserva o pior caso e acerta depois.** Somar o gasto só no final deixaria vários pedidos simultâneos passarem juntos. Um teste dispara 50 ao mesmo tempo e confirma que só 10 cabem.
- **Erro 4xx não tenta outro modelo.** Se o pedido está errado, repetir em outro fornecedor só esconde o problema.
- **Custo em microdólares inteiros**, arredondado para cima.

## Limites

- A autenticação é por chave. SSO ficaria em um proxy na frente ou trocando a função `usuario_atual`.
- O mascaramento usa padrões de texto: não reconhece nome de pessoa nem endereço.
- A instrução contra ordens escondidas em documento ajuda, mas não garante proteção contra prompt injection.
- A reserva usa uma estimativa de tokens (3 caracteres por token). O acerto final usa o número que o provedor informa.
- O disjuntor fica em memória e o consumo em SQLite: serve para um processo, não para várias réplicas.
- O adaptador HTTP foi testado com um servidor falso, não com um fornecedor real. Os preços da demo são fictícios.

## Testes

```bash
pytest
```

Licença MIT.
