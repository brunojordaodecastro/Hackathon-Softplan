# Hackathon-Softplan

Aplicação local com três ferramentas na mesma interface web:

| Aba | O que faz |
| --- | --- |
| **Documentos** | Recebe PDF, DOCX e CSV (até 10), divide em trechos e grava os vetores no Neo4j. |
| **Chatbot** | Responde perguntas com base nesses documentos (RAG) e mostra os trechos usados. |
| **Mapa** | **Pré-validador Sinter**: importa o cadastro imobiliário e os lotes, valida pelas regras do Sinter, mostra as pendências no mapa e ajuda o servidor a corrigir e revalidar. |

Tudo roda na máquina: Neo4j como banco, llama.cpp para embedding e rerank, Ollama para o modelo de chat (OLMoE-1B-7B). A aba Mapa é uma funcionalidade separada do RAG. Ela grava em rótulos próprios do Neo4j e só consulta os documentos como fonte complementar do assistente.

---

## Arquitetura

```
frontend (React + Vite, :5173)  ──/api──►  backend FastAPI (:8000)
                                              │
     ┌────────────────────────────────────────┼─────────────────────────────┐
     │ RAG (abas Documentos e Chatbot)        │ Pré-validador Sinter (aba Mapa)
     │  backend/ingestao, busca, chatbot      │  backend/sinter
     │  (:Documento)-[:TEM_CHUNK]->(:Chunk)   │  (:Importacao)-[:CONTEM]->(:Imovel)-[:NO_LOTE]->(:Lote)
     │  índice vetorial + full-text           │  (:Imovel)-[:TEM_CORRECAO]->(:Correcao)
     │                                        │  índice espacial em Lote.centro
     └──────────────┬─────────────────────────┴───────────────┬─────────────┘
                    ▼                                         ▼
        Neo4j (:7687)   llama.cpp embedding (:8084)   rerank 0.6B (:8083)   Ollama (:11434)
```

| Serviço | Porta | Usado por |
| --- | --- | --- |
| Frontend (Vite) | 5173 | navegador |
| API (FastAPI/uvicorn) | 8000 | frontend, pelo proxy `/api` |
| Neo4j (Bolt / navegador) | 7687 / 7474 | todas as abas |
| llama.cpp: embedding Qwen3-Embedding-8B | 8084 | Documentos, Chatbot e busca do assistente do Mapa |
| llama.cpp: rerank Qwen3-Reranker-0.6B | 8083 | Chatbot |
| llama.cpp: rerank 8B | 8082 | desligado na demo (`BUSCA_USAR_DENSO=false`) |
| Ollama: OLMoE-1B-7B-Instruct | 11434 | Chatbot e assistente do Mapa |

---

## Instalação

Pré-requisitos: Windows, Python 3.12 e `winget`.

```powershell
.\instalar.bat
copy .env.example .env      # depois edite a senha do Neo4j
```

O `instalar.bat` roda `dependencias\install.ps1`, que instala o uv, cria o `.venv` com `uv sync`, baixa o Neo4j (e o Java 21, se faltar), o llama.cpp, o modelo de embedding (cerca de 5 GB) e o Node.js, e roda `npm install` no `frontend`. Detalhes em [`dependencias/README.md`](dependencias/README.md).

O instalador **ainda não** cuida de dois serviços. Eles precisam ser instalados à mão:

- **Ollama e o modelo de chat**: instale o [Ollama](https://ollama.com) e baixe o modelo:
  ```powershell
  ollama pull hf.co/allenai/OLMoE-1B-7B-0125-Instruct-GGUF:Q4_K_M
  ```
- **Reranker 0.6B**: baixe o `Qwen3-Reranker-0.6B-Q4_K_M.gguf` e sirva na porta 8083 (comando abaixo).

---

## Como subir

Use um terminal por serviço, todos a partir da raiz do projeto.

```powershell
# 1. Neo4j + servidor de embedding (8084)
.\iniciar.bat

# 2. Reranker rápido (8083)
llama-server -m <pasta>\Qwen3-Reranker-0.6B-Q4_K_M.gguf --reranking --pooling rank --embedding --host 127.0.0.1 --port 8083 -c 8192 -ub 8192

# 3. Ollama: costuma subir sozinho com o Windows. Se não subir:
ollama serve

# 4. API (8000)
uv run python -m backend.api

# 5. Frontend (5173)
cd frontend
npm run dev
```

Abra **http://localhost:5173**. Para conferir os serviços, use `http://127.0.0.1:8000/api/health`: o retorno deve ter `"ok": true` e todos os itens `true`.

A aba Mapa precisa só do Neo4j e da API. Sem o Ollama, o "Como resolver?" usa o texto da própria regra e as perguntas livres ficam indisponíveis.

---

## Roteiro de teste da aba Mapa

### Base piloto com falhas (40 imóveis)

Os arquivos estão em `testes/dados/sinter_piloto/`, no leiaute do Sinter (`inscricaoImobiliaria`, `tipoImovel`, `cep`…). Selecione `imoveis.csv` e `lotes.geojson`. Se o `gabarito.csv` for escolhido junto, ele é ignorado, porque serve só para conferir depois.

Resultado esperado, o mesmo do mockup: **40 imóveis · 5 pendências cadastrais · 1 alerta de mapa**.

| Imóvel | Pendência detectada | Regra |
| --- | --- | --- |
| `01.13.0013.1803` | CEP ausente | `CEP-001` |
| `01.04.0004.0904` | CEP inválido (`12345`) | `CEP-001` |
| `01.12.0078.0062` | Bairro ausente com `temBairro=true` | `BAIRRO-001` |
| `01.03.0058.0282` | Territorial com área construída (`12.5`) | `TERR-002` |
| `01.02.0018.0545.001` | Área construída ausente em predial | `PRED-001` |
| `01.06.0017.0541.001` | Lote sem geometria; o imóvel continua na lista | `GEO-001` |

Os outros 34 imóveis passam nas regras testadas. Compare com o `gabarito.csv`. Nessa base não há arquivo de referência, então o assistente não sugere valor: ele indica o dado a confirmar, como pede o gabarito ("sem estimar o valor").

### Amostra original com evidência (teste de ponta a ponta da especificação)

Os arquivos estão em `testes/dados/sinter/demo/`:

| Arquivo | Conteúdo |
| --- | --- |
| `cadastro_imobiliario_copia.csv` | Amostra de São Bento do Sul com a área construída da unidade `01.02.0018.0545.001` apagada. |
| `cadastro_imobiliario_original.csv` | Amostra original, sem alterações. É a evidência. |
| `lotes.geojson` | 10 polígonos dos lotes, em EPSG:4326. |

1. **Importar.** Na aba **Mapa**, clique em *Selecionar arquivos* e escolha os três arquivos de uma vez. O sistema reconhece o papel de cada um: o GeoJSON vira os lotes, o CSV com "original" no nome vira a referência e o outro CSV vira o cadastro. Clique em *Importar e validar*.
   - Resultado esperado: 10 imóveis e 10 lotes; 5 com pendência (as 5 unidades, sem tipo arquitetônico) e 5 terrenos que passaram nas regras testadas. O rodapé do mapa mostra os contadores.
2. **Conferir a pendência.** No filtro *Com pendência*, selecione `01.02.0018.0545.001`. O mapa aproxima e destaca o lote em vermelho. O painel da direita mostra *Área construída ausente* (regra `PRED-001`) e *Tipo arquitetônico ausente* (regra `PRED-002`).
3. **Como resolver?** Na pendência `PRED-001`, clique em *Como resolver?*. O assistente explica a regra e cita a fonte (*Manual do Sinter – Modelo de Dados*). A evidência traz o valor **426.64** de `cadastro_imobiliario_original.csv, linha 10`.
4. **Confirmar e revalidar.** Os campos já vêm preenchidos com o valor e a fonte da evidência. Clique em *Confirmar e revalidar*. A mensagem *Resolvida: PRED-001* aparece, e o histórico mostra `vazio → 426.64` com a fonte e a data.
   - O imóvel continua *Com pendência* por causa do tipo arquitetônico, que a amostra não traz. Para ver o status passar a *Passou nas regras testadas*, abra *Como resolver?* em `PRED-002`, informe `02` (Apartamento) e uma fonte, por exemplo "ficha da edificação".
5. **Pergunta livre.** No campo do rodapé do assistente, pergunte algo jurídico, por exemplo *"Por que este imóvel ainda não recebe o CIB?"*. Depois pergunte algo fora do tema, por exemplo *"Qual a receita de bolo de cenoura?"*. Essa segunda pergunta é recusada sem consultar o modelo.

Outros pontos para observar:
- Clicar em um lote no mapa seleciona o imóvel correspondente.
- O terreno `01.01.0003.0096` passou nas regras, mas tem um **aviso**: a `area_total_construida` está preenchida num imóvel territorial.
- Quatro imóveis têm um **aviso** de área (`GEO-003`), porque o polígono difere mais de 10% da área cadastral: `01.02.0019.0915`, `01.13.0013.1803`, `01.04.0007.0336.001` e `01.01.0058.0127.004`. Avisos aparecem no painel, mas não bloqueiam o imóvel.

O mesmo fluxo pode ser repetido por script, pela API real. O script apaga os dados que cria:

```powershell
uv run python -m testes._e2e_sinter http://localhost:5173
```

---

## Pré-validador Sinter: como funciona

### 1. Importação (`backend/sinter/importacao.py`, `geo.py`)
- O CSV traz uma linha por unidade. **Todos os valores são lidos como texto**, então `inscricao_imobiliaria` e `geolot` preservam pontos e zeros. O separador pode ser `,` ou `;`.
- Os dois leiautes são aceitos. Os nomes das colunas são normalizados, então `inscricaoImobiliaria`, `Inscrição Imobiliária` e `inscricao_imobiliaria` são a mesma coluna, e `tpArquitetonico` vira `tipo_arquitetonico`.
  - **Leiaute municipal**: o `tipo_cadastro` passa pelo de-para.
  - **Leiaute do Sinter**: o `tipoImovel` é conferido direto no domínio do Sinter.
- As colunas obrigatórias são `geolot`, a inscrição e o tipo, que pode vir como `tipo_cadastro` ou `tipoImovel`.
- Os lotes vêm em um GeoJSON `FeatureCollection` em EPSG:4326. O **cruzamento é feito por `geolot`**, e várias unidades podem compartilhar o mesmo polígono.
- O CSV de referência, opcional, é cruzado pela inscrição e guardado como **evidência**. Ele não altera os dados importados.

### 2. Regras versionadas em JSON (`backend/sinter/regras/`)
| Arquivo | Conteúdo |
| --- | --- |
| `regras_sinter.json` | Regras com campo, verificação, severidade, ação sugerida e trecho oficial da fonte. |
| `dominios_sinter.json` | Domínios do Sinter: tipo do imóvel e tipo arquitetônico (01 Casa … 11 Galpão). |
| `dominio_municipal.json` | De-para de `tipo_cadastro` de São Bento do Sul: 1 Terreno → territorial, 2 Unidade → predial, 3 Rural → sem enquadramento. |

O de-para é **conferido ao carregar**: cada tipo municipal precisa apontar para um `tipoImovel` que existe no Sinter. Ele é aplicado **antes** das regras condicionais. Sem enquadramento, as regras que dependem do tipo não rodam e o imóvel recebe a pendência `DOM-001`.

| Regra | Verificação | Severidade |
| --- | --- | --- |
| `INSC-001` / `INSC-002` | Inscrição vazia, com mais de 45 caracteres ou repetida no arquivo | erro |
| `TERR-001` | Área do terreno ausente, não numérica, ≤ 0 ou com mais de 12 inteiros / 4 decimais | erro |
| `PRED-001` / `PRED-002` | Imóvel predial exige área construída e tipo arquitetônico do domínio | erro |
| `TERR-002` / `TERR-003` | Imóvel territorial: área construída e tipo arquitetônico sem preenchimento | erro |
| `TERR-004` | Terreno com `area_total_construida` no lote | aviso (não bloqueia) |
| `CEP-001` / `LOGR-001` | CEP com 8 dígitos e logradouro obrigatório, verificados só se a coluna existir | erro |
| `BAIRRO-001` | Bairro obrigatório quando `temBairro = true` | erro |
| `GEO-001` / `GEO-002` | Lote sem polígono; geometria vazia, inválida ou diferente de Polygon/MultiPolygon | alerta de mapa |
| `GEO-003` | Área do polígono, em SIRGAS 2000 / UTM 22S (EPSG:31982), difere mais de 10% da área cadastral | aviso (área SIG e cadastral são campos distintos) |

Cada pendência devolve **campo, valor observado, regra, severidade e fonte**. O status do imóvel pode ser:
- **Com pendência**: há algum erro;
- **Alerta de mapa**: há só alertas;
- **Passou nas regras testadas**: não há erros nem alertas. Avisos não bloqueiam.

Decisões sobre a amostra:
- A área construída do Sinter é a coluna `area_construida`. Um `0.0` conta como sem preenchimento.
- O CSV não tem tipo arquitetônico, então as unidades ficam pendentes nessa regra. É uma pendência real, que depende de dado complementar.
- CEP, logradouro e bairro aparecem como "não verificados" quando o arquivo não tem essas colunas, como na amostra original. A base piloto tem as três.

### 3. Persistência no Neo4j (`backend/sinter/repositorio.py`)
Os rótulos são próprios e ficam isolados dos `:Documento`/`:Chunk` do RAG:

```
(:Importacao)-[:TEM_LOTE]->(:Lote {geolot, geojson, bbox, centro: point, area_m2})
(:Importacao)-[:CONTEM]->(:Imovel {inscricao_imobiliaria, geolot, ... como texto})
(:Imovel)-[:NO_LOTE]->(:Lote)
(:Imovel)-[:TEM_REFERENCIA]->(:Referencia)
(:Imovel)-[:TEM_CORRECAO]->(:Correcao {valor_anterior, valor_novo, fonte, status_antes, status_depois, criada_em})
```

`Lote.centro` tem índice espacial (`POINT INDEX lote_centro`), usado para listar os lotes vizinhos ao assistente. Cada correção é gravada só se o valor atual ainda for o lido antes da revalidação. Se outro servidor tiver alterado o campo nesse meio-tempo, a API responde 409.

### 4. Assistente (`backend/sinter/assistente.py`)
O código detecta e revalida as pendências; o modelo local só explica. As fontes que entram no prompt são:

| Marcador | Fonte |
| --- | --- |
| `[F#]` | Trecho oficial da regra (JSON versionado) |
| `[E#]` | Evidência do arquivo de referência ligado ao imóvel |
| `[L#]` | Lote e vizinhos, pelo índice espacial |
| `[D#]` | Trechos dos documentos ingeridos na aba Documentos (banco de vetores) |

Proteções que ficam no código, sem depender do modelo:
- **Valor sugerido** só quando ele existe na evidência e passa na mesma regra ao revalidar. Sem evidência, a resposta indica o **dado a confirmar**.
- **Perguntas livres só de tema jurídico**: um filtro de vocabulário recusa outros assuntos antes de chamar o modelo. Se o modelo recusar e continuar escrevendo, só a recusa é devolvida.
- **Modelo fora do ar**: a explicação é montada a partir do texto da regra.
- **Quem confirma é o servidor**: nada é alterado sem *Confirmar e revalidar*, e a fonte da correção é obrigatória.

### 5. Rotas
| Método | Rota | Função |
| --- | --- | --- |
| `POST` | `/api/importacoes` | Recebe `cadastro` (CSV), `lotes` (GeoJSON) e `referencia` (CSV, opcional), cruza e valida. |
| `GET` | `/api/importacoes/{id}/imoveis` | Imóveis, status, pendências, extensão do mapa e GeoJSON dos lotes. |
| `PATCH` | `/api/importacoes/{id}/imoveis/{inscricao}` | `{campo, valor, fonte, observacao}`: registra a correção e revalida. |
| `POST` | `/api/assistente/explicar` | `{importacao_id, inscricao, pendencia_id}`: explicação, próxima ação e fonte. |
| `POST` | `/api/assistente/perguntar` | `{importacao_id, inscricao, pergunta}`: pergunta jurídica livre. |
| `GET` | `/api/assistente/status` | Indica se o Ollama está no ar. |

A documentação interativa fica em `http://127.0.0.1:8000/docs`.

---

## Abas Documentos e Chatbot (RAG)

- **Documentos**: o envio passa por `backend/ingestao`, que extrai o texto, divide em trechos e gera os embeddings (Qwen3-Embedding-8B, 4096 dimensões). Tudo é gravado no Neo4j com índice vetorial e full-text (BM25).
- **Chatbot**: `backend/busca` faz a busca vetorial e a BM25, funde os resultados (RRF) e reordena com o reranker 0.6B. Em seguida, `backend/chatbot` monta o prompt com os trechos e responde em português pelo Ollama.
- Detalhes da interface ficam em [`frontend/README.md`](frontend/README.md).

Dica: envie o Manual do Sinter na aba Documentos. Assim, o assistente do Mapa também cita trechos dele (`[D#]`).

---

## Testes

```powershell
uv run pytest testes/unit -m "not instalacao"          # unitários (sem serviços externos)
uv run pytest testes/integracao                         # integração: Neo4j, llama.cpp e Ollama no ar
uv run pytest testes/integracao/test_sinter_neo4j.py    # só o pré-validador no Neo4j real
uv run ruff check backend testes && uv run ruff format --check backend testes
cd frontend; npm run build; npm run lint
```

Os testes de integração são pulados quando o serviço necessário está fora do ar.

---

## Limitações conhecidas

- O modelo de chat é pequeno (1B ativo). As explicações às vezes saem longas ou imprecisas. O valor sugerido e a fonte não dependem dele, mas o texto livre deve ser lido com atenção.
- O filtro de tema jurídico é por vocabulário e conservador: uma pergunta jurídica com termos incomuns pode ser recusada.
- O recorte das regras não cobre todos os campos do Sinter. Faltam, por exemplo, destinação, tipo de logradouro, bairro e titulares. A amostra também não traz CEP, logradouro nem tipo arquitetônico.
- Só o de-para de São Bento do Sul está configurado. Outro município precisa do seu próprio `dominio_municipal.json`.
- O instalador ainda não instala o Ollama nem baixa o reranker.

## Fontes

- [Manual do Sinter – Modelo de Dados (Payload)](https://docs.receitafederal.gov.br/sinter/literal/guide/ui/modelo-dados-payload.html) e [domínio Tipo Imóvel](https://docs.receitafederal.gov.br/sinter/literal/api/dominios/tipo-imovel.html), Receita Federal (versão 1.18).
- [Domínio Tipo Arquitetônico](https://docs.receitafederal.gov.br/sinter/literal/api/dominios/tipo-arquitetonico.html), Receita Federal.
- [Cadastro Imobiliário de São Bento do Sul (MapServer/14)](https://geo.saobentodosul.sc.gov.br/server/rest/services/integracao/Cadastro_Imobiliario/MapServer/14) e [lotes (MapServer/0)](https://geo.saobentodosul.sc.gov.br/server/rest/services/integracao/Cadastro_Imobiliario/MapServer/0).
- Amostra pública em `testes/dados/sinter/`, que acompanha a especificação do hackathon (`LEIA-ME.md`).
