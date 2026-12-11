# Camada de dados (`dados/`)

A pasta `dados/` é a única parte do projeto que fala com o Neo4j. A ingestão (`backend/ingestao`) e a busca (`backend/busca`) chamam essa camada e não escrevem Cypher.

Fluxos passo a passo: [fluxo-ingestao-busca.md](fluxo-ingestao-busca.md).

## Arquivos

| Arquivo | Responsabilidade |
|---|---|
| `conexao.py` | `ConfigNeo4j` (lê `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD` e `NEO4J_DATABASE` do `.env`), `criar_driver` e `verificar_conexao`. |
| `esquema.py` | Cria constraints e índices. Pode rodar a cada inicialização. Confere se a dimensão do índice vetorial é a do modelo. |
| `modelos.py` | Dataclasses imutáveis: `Documento`, `Chunk`, `ChunkEncontrado` e `DocumentoArmazenado`. |
| `repositorio.py` | `RepositorioDocumentos`: salvar, remover, listar, obter, contar chunks e checar se o documento já existe. |
| `busca.py` | `BuscadorChunks`: busca vetorial, busca textual (BM25) e contagem de chunks. Também tem `escapar_lucene`. |

## Modelo do grafo

```mermaid
graph LR
    D["(:Documento)<br/>id, caminho, nome,<br/>n_caracteres, n_chunks, ingerido_em"]
    C0["(:Chunk 0)<br/>id, documento_id, indice,<br/>texto, n_tokens, embedding"]
    C1["(:Chunk 1)"]
    C2["(:Chunk 2)"]
    D -- TEM_CHUNK --> C0
    D -- TEM_CHUNK --> C1
    D -- TEM_CHUNK --> C2
    C0 -- PROXIMO --> C1
    C1 -- PROXIMO --> C2
```

- `Documento.id` é o SHA-256 do texto já normalizado. O mesmo conteúdo sempre gera o mesmo `id`.
- `Chunk.id` tem o formato `<documento_id>:<indice>`.
- `TEM_CHUNK` liga o documento a cada chunk. `PROXIMO` liga os chunks em ordem de leitura.

## Esquema (criado por `criar_esquema`)

| Objeto | Tipo | Para que serve |
|---|---|---|
| `documento_id` | constraint de unicidade | Impede dois documentos com o mesmo conteúdo. |
| `chunk_id` | constraint de unicidade | Impede chunks repetidos. |
| `documento_caminho` | índice | Achar rápido o documento anterior de um arquivo ao reingerir. |
| `chunk_embedding` | índice vetorial (HNSW, cosseno) | Busca semântica. Dimensão 4096, igual ao Qwen3-Embedding-8B. |
| `chunk_texto` | índice full-text (Lucene, BM25) | Busca por palavras, com o analisador `brazilian` (stemming e stop words do português). |

## Decisões de projeto

- **Uma transação por documento.** `salvar` grava documento, chunks, vetores e relações de uma vez. Se algo falhar, o banco fica como estava.
- **Reingestão substitui, não acumula.** Antes de gravar, `salvar` apaga qualquer documento com o mesmo `id` ou o mesmo `caminho`, com os chunks dele. Um arquivo editado não deixa chunks velhos.
- **Lotes de 50 chunks por `UNWIND`.** Um vetor de 4096 floats ocupa cerca de 32 KB. Lotes menores mantêm cada requisição pequena.
- **Busca com a cláusula `SEARCH` do Cypher 25** (Neo4j 2026.01 ou mais novo). Ela substitui `db.index.vector.queryNodes` e `db.index.fulltext.queryNodes`, que estão obsoletos.
- **Consulta textual escapada.** `escapar_lucene` escapa `?`, `:`, `"` e outros caracteres, e passa tudo para minúsculas. A pergunta do usuário vira uma lista de termos ligados por OR, sem operadores.
- **Scores diferentes.** A busca vetorial devolve cosseno normalizado em [0, 1]. A busca textual devolve BM25, sem limite superior. Por isso a camada de busca junta as duas listas pela posição (RRF) e não pelo valor do score.
- **O driver é de quem chama.** Repositório e buscador nunca fecham o driver. Quem cria o driver fecha.
- **Dimensão travada.** Se o índice vetorial já existir com outra dimensão, `criar_esquema` levanta `ErroEsquema`. Para trocar de modelo de embedding é preciso `DROP INDEX chunk_embedding` e reingerir tudo.

## Limitações conhecidas

- **Mesmo conteúdo em dois caminhos.** O `id` vem do conteúdo, então o segundo arquivo idêntico é ignorado (`documento_existe`) e não aparece como documento separado. Com `forcar=True`, ele substitui o primeiro, pois o `id` é o mesmo.
- **Sem versão do modelo de embedding.** Nada no grafo registra com qual modelo os vetores foram gerados. Só a dimensão é conferida. Dois modelos diferentes com 4096 dimensões passariam na checagem e misturariam vetores incompatíveis.
- **`PROXIMO` ainda não é usado nas buscas.** As consultas atuais devolvem só os chunks encontrados, sem os vizinhos.
- **`listar` sem paginação.** Devolve todos os documentos. Com muitos documentos, vira um problema.
- **Legado.** `backend/memory.py` guarda memórias em nós `:Memory`, fora deste esquema, e não passa por `dados/`.

## Ideias para evoluir

1. **Expandir o contexto pelos vizinhos.** Depois do rerank, buscar o chunk anterior e o seguinte via `PROXIMO` para dar mais contexto ao modelo de chat. A relação já existe no grafo.
2. **Registrar o modelo de embedding.** Guardar `modelo_embedding` e `dimensao` em cada `:Documento` (ou em um nó de configuração) e recusar a busca se não bater com o modelo atual.
3. **Reingestão incremental.** Guardar um hash por chunk e regravar só os que mudaram. Hoje qualquer edição regrava o documento inteiro e gera todos os vetores de novo, que é a etapa mais lenta.
4. **Sobreposição entre chunks.** Os chunks têm 1024 tokens fixos, sem sobreposição. Uma sobreposição pequena evita cortar uma resposta no limite entre dois chunks.
5. **Coleções ou usuários.** Adicionar uma propriedade (`colecao`, `dono`) em `:Documento` e filtrar nas buscas, se o sistema passar a atender mais de um grupo.
6. **Paginação e ordenação em `listar`.** Receber `limite` e `deslocamento`, com índice em `ingerido_em`.
7. **Busca híbrida em uma consulta só.** Hoje são duas consultas (vetorial e textual) e a fusão RRF roda em Python. Dá para medir se uma consulta única compensa a complexidade.
8. **Migração de modelo.** Um comando que cria um segundo índice vetorial para o modelo novo, reingere em segundo plano e só então troca. Hoje a troca exige apagar o índice.
