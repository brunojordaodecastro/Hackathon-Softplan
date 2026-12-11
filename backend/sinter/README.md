# Pré-validador Sinter/CIB

Valida a base de imóveis da prefeitura (NDJSON no formato do Sinter) antes do envio e explica
cada pendência. A decisão é sempre do código e do `regras_sinter_v1_12.json`. A LLM só explica, e
a resposta dela é conferida em código antes de ir para a tela.

Branch `soft001`. Este README diz o que está pronto, como usar e o que falta
([Pendências](#pendências)).

## O que está na branch

| Arquivo | O que é |
|---|---|
| `backend/sinter/validar.py` | Regras e `validar_arquivo()`, que devolve os dados da validação. Também roda pela linha de comando |
| `backend/sinter/explicacao.py` | Chamada à LLM (mesmo Ollama do chatbot) e validação da resposta, com fallback para o texto fixo |
| `backend/sinter/regras_sinter_v1_12.json` | Domínios e regras do Manual Operacional v1.12, regras do produto (G, P e D) e um texto fixo de explicação por regra |
| `backend/sinter/rag/rag_campos.json` | Um trecho do manual por campo do CIB. Vai na entrada da LLM |
| `backend/sinter/rag/baixar_documentos.py` | Baixa os documentos oficiais e gera `rag_chunks.jsonl` (fora do git) |
| `backend/sinter/areas_lotes_mapa.json` | Exemplo de área por lote, com uma entrada. Na base real a área vem do `lotes.geojson` |
| `dados_demo/imoveis_exemplo.ndjson` | 10 imóveis simulados: 1 certo e 9 com as falhas do Sinter. O campo `_caso` descreve o erro |
| `dados_demo/sao_bento/` | 40 imóveis reais de São Bento do Sul, sem titulares, com `lotes.geojson`. Fonte e limitações no `LEIA-ME.txt` |
| `dados_demo/sao_bento_falhas/` | A mesma base com 6 falhas inseridas e `gabarito.csv` |
| `testes/unit/test_sinter.py` | Testes do `pytest`, sem rede. Também roda as baterias abaixo |
| `testes/sinter/` | Baterias do autor do validador: 40 casos de borda, fuzz de falhas combinadas e comparação com gabarito |

## Como rodar

Da raiz do repositório:

```bash
python -m pytest testes/unit/test_sinter.py          # 44 testes, sem rede
python backend/sinter/validar.py                     # 10 imóveis simulados
python backend/sinter/validar.py --arquivo dados_demo/sao_bento/inclusoes.ndjson --lotes dados_demo/sao_bento/lotes.geojson
python backend/sinter/validar.py --mostrar-prompt    # mostra o que a LLM recebe
python backend/sinter/validar.py --llm               # explica cada pendência
python testes/sinter/comparar_gabarito.py dados_demo/sao_bento_falhas
python testes/sinter/testes_falhas.py 20000          # fuzz maior
```

Resultados esperados:

- Simulados: 1 de 10 prontos.
- Base real: 40 de 40 prontos, com 3 alertas de área G01 (`01.17.0021.0470`, `01.06.0003.1285` e
  `01.17.0070.0225`).
- Gabarito: 6 de 6.
- Casos de borda: 40 de 40.
- Fuzz: 88 de 88 falhas isoladas, todas as combinações e 9 de 9 arquivos ruins.

A linha de comando grava `prontos_para_envio.ndjson` no diretório atual (`--saida` muda o
caminho). O arquivo está no `.gitignore`.

## Uso pela API

```python
from backend.sinter import validar

# lote -> m²; sem isso (None), as regras G01 e G03 não rodam
areas = validar.carregar_lotes("dados_demo/sao_bento/lotes.geojson")

# texto ou bytes do NDJSON; não imprime, não grava e não guarda estado
r = validar.validar_arquivo(conteudo_do_upload, areas)

r["percentual"], r["por_regra"]  # painel
r["registros_prontos"]  # exportação, já sem Titular/ITBI
for im in r["imoveis"]:
    # im["status"] define a cor do lote no mapa
    for p in im["pendencias"]:
        entrada = validar.montar_entrada_llm(im["inscricao"], im["contexto"], p)
        texto = validar.explicar_seguro(entrada)
```

### Resultado de `validar_arquivo`

| Chave | Conteúdo |
|---|---|
| `total`, `prontos`, `com_alerta`, `percentual` | Contagens. `prontos` inclui os imóveis só com alerta |
| `por_regra` | Quantas pendências por regra, por exemplo `{"G01": 3}`. Linha que não é JSON conta como `JSON` |
| `avisos` | Avisos do arquivo, por exemplo leitura em latin-1 |
| `imoveis` | Um item por linha não vazia (ver abaixo) |
| `registros_prontos` | Registros que podem ir no NDJSON de envio, sem Titular/ITBI e sem chaves `_` |
| `manual` | Versão do manual das regras |

Cada imóvel tem:

- `id` (`L<linha>`), `linha` e `inscricao`.
- `status`, que pode ser:
  - `pronto`: sem pendência.
  - `alerta`: só avisos, como a G01. Pode ser enviado.
  - `pendente`: impede o CIB.
  - `invalido`: a linha não é JSON. O erro fica em `erro_json`.
- `impede_cib`.
- `caso`, que só aparece nos simulados.
- `contexto`, com os campos que podem ir para a LLM.
- `pendencias`.

Cada pendência tem:

- `id`, no formato `L<linha>:<regra>:<campo>`.
- `regra`, `campo`, `problema` e `valor`.
- `quem_corrige`: `servidor`, `cidadao` ou `servidor_ou_cidadao`.
- `impede_cib`.
- `explicacao`: o texto fixo, com `para_servidor`, `para_cidadao` e `documento_sugerido`.

O vínculo com o mapa usa `chave_lote()`. A chave é o `idParcela`, ou a inscrição sem o sufixo da
unidade (`01.02.0018.0545.001` vira `01.02.0018.0545`). No `lotes.geojson`, ela é a propriedade
`geolot`.

### Explicação da LLM

`explicar_seguro(entrada)` devolve `para_servidor`, `para_cidadao`, `documento_sugerido`,
`origem` e `motivos_rejeicao`. A `origem` é `llm` quando a resposta passou na validação, e
`regra` quando o texto veio do JSON de regras. Quando a origem for `llm`, a tela deve mostrar que
o texto foi gerado por IA.

A validação rejeita a resposta da LLM quando acontece qualquer um destes casos:

- faltam as 3 chaves ou o texto passa do tamanho máximo;
- aparece um número que não está na entrada (na regra G, só valem os de `problema` e `valor`);
- aparece lei, decreto, prazo ou multa que não está nos textos recebidos;
- a resposta dá um veredito, como "está correto" ou "pode ignorar";
- a resposta sugere um valor para preencher.

Quando a resposta é rejeitada, ou a LLM está fora do ar, o texto vem do JSON de regras. A função
nunca levanta erro.

A LLM usa o mesmo Ollama do chatbot, com as variáveis do `.env.example`: `OLLAMA_URL`,
`CHAT_MODEL`, `CHAT_NUM_CTX` e `CHAT_MAX_TOKENS`. A temperatura fica fixa em 0. Outras
variáveis:

- `LLM_API=openai` troca para um servidor compatível com a API da OpenAI (llama.cpp).
- `LLM_BASE_URL`, `LLM_MODEL` e `LLM_TIMEOUT_S` sobrescrevem a URL, o modelo e o timeout.

Para usar outro cliente, como o `ClienteOllama` da main, passe `chamar=função`.

## Regras de dados

- Os blocos `Titular` e `ITBI` são descartados na leitura. Não vão para a tela, para a LLM nem
  para a exportação.
- O `contexto` enviado à LLM é uma lista fixa: `tipoImovel`, `tpArquitetonico`,
  `destinacaoImovel`, `areaTerreno`, `areaConstruida` e `temBairro`.
- `validar_arquivo` não guarda nada. Quem chama decide por quanto tempo mantém o resultado e
  precisa apagá-lo depois.
- A base de São Bento é dado público, extraído em 11/12/2026 do MapServer da prefeitura, sem
  titulares. Fonte, recorte e limitações estão em `dados_demo/sao_bento/LEIA-ME.txt`.

## Pendências

### Integração com a API e o frontend (main)

1. **Rotas.** Nenhuma rota do validador existe. O `backend/api/app.py` da main tem `health`,
   `models`, `chat` e `documents`. Faltam:
   - `POST /api/validacao` (upload);
   - `GET /api/validacao/resumo`;
   - `POST /api/explicar`;
   - a rota do mapa;
   - `GET /api/exportar`.

   As funções acima já entregam os dados de cada uma.
2. **Contrato do mapa.** O `api.js` espera `/api/locations` com pontos
   `{id, name, lat, lng, description, source}`. O validador precisa de polígonos coloridos por
   `status`. Falta decidir entre uma rota nova (por exemplo, GeoJSON dos lotes com `status` em
   `properties`) e mudar o contrato de `/api/locations`.
3. **Estado entre chamadas.** O resumo, a explicação e a exportação dependem do resultado do
   upload. Falta definir onde guardá-lo durante a sessão e quando apagá-lo.
4. **Chatbot.** O `/api/chat` da main responde sobre documentos do Neo4j e não recebe pendência.
   Para explicar uma pendência, a rota chama `explicar_seguro`. Se o chat também for responder
   sobre pendências, falta decidir como passar a pendência para ele.
5. **Frontend.** A aba `frontend/src/Validacao.jsx` não existe. Ela deve ter:
   - upload;
   - painel;
   - lista de pendências;
   - mapa em polígonos;
   - explicação;
   - exportar;
   - a tela simulada do protocolo do cidadão.
6. **Upload em CSV com de-para.** Não está implementado. `validar_arquivo` só lê NDJSON. O
   `dados_demo/sao_bento/imoveis.csv` serve de exemplo.
7. **Merge com a main.** A `soft001` saiu da main em `9cef1f0` e não tem a main atual
   (`bedbe6e`). A simulação de merge com a `bedbe6e` não tem conflitos. Na árvore mesclada,
   passam o `ruff check`, o `ruff format --check` (ruff 0.17.7), o
   `testes/unit/test_docstrings.py` e o `testes/unit/test_sinter.py`. O resto da suíte da main
   (Neo4j, chatbot, API) não foi rodado.

### Validador e conteúdo

8. **LLM com servidor real.** A chamada não foi testada com um Ollama no ar. Os testes usam
   respostas simuladas, e sem servidor tudo cai no texto fixo. O modelo padrão (OLMoE-1B-7B) é
   pequeno, então a taxa de rejeição pode ser alta. Para medir, rode `--llm` com o Ollama no ar.
9. **Limites da validação da resposta.** A validação é por regex. Ela não avalia idioma nem a
   qualidade do texto.
10. **Trechos dos documentos.** `trechos_documentos` é uma busca por palavra no
    `rag_chunks.jsonl`. Ela traz quase sempre as páginas 7 e 8 do manual, com cabeçalho. Sem o
    arquivo, a lista vem vazia, e a explicação continua com o `trecho_oficial`. A busca do Neo4j
    da main pode substituir essa busca.
11. **Conferências contra o manual.**
    - O `rag_campos.json` foi transcrito à mão. Confira com o PDF antes da apresentação.
    - O `tipoLogradouro` é validado pela faixa de 1 a 311, conforme a documentação web atual. A
      faixa não foi conferida nesta branch.
12. **Gabarito dos 40 documentos do colaborador.** Ainda não foi recebido. Os testes usam a base
    de São Bento e o gabarito de 6 falhas. Quando chegar, entra como mais um teste em
    `test_sinter.py`.
13. **Envio.** A exportação gera o NDJSON dos prontos. Ainda não foram feitos:
    - a divisão em lotes de até 200 UIs;
    - o ZIP para envio por arquivo;
    - a transmissão, que na demo é simulada.
14. **Dependências do `baixar_documentos.py`.** Ele usa `requests`, `pypdf` e `beautifulsoup4`,
    que não estão no `pyproject.toml`. Só servem para gerar o `rag_chunks.jsonl`. O validador
    usa só a biblioteca padrão e o `httpx`, que já está no projeto.

### Mudanças em relação ao validador original

- O `validar.py` virou biblioteca. Antes, o bloco principal lia, validava e imprimia, e a área dos
  lotes vinha de variáveis globais. Agora `checar()` recebe `areas_lotes` e a linha de comando é
  uma `main()` fina. A saída da linha de comando e das baterias ficou idêntica byte a byte.
- O NDJSON exportado sai sem os blocos Titular/ITBI. Antes, eles eram copiados se viessem no
  arquivo.
- A chamada à LLM passou do `requests` para o `httpx` e usa o Ollama e as variáveis do chatbot.
- `testes_ficticios.py`, `testes_falhas.py` e `comparar_gabarito.py` foram de `backend/sinter/`
  para `testes/sinter/`.
- O código passou a seguir o padrão da main: docstrings NumPy, anotações de tipo e `ruff`.
