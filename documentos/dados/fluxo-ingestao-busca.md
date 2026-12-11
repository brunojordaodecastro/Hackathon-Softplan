# Fluxo de dados: ingestão e busca

Este documento descreve o caminho de um arquivo até o Neo4j (ingestão) e o caminho de uma pergunta até os chunks (busca). A camada `dados/` é usada nos dois.

## 1. Ingestão

```mermaid
sequenceDiagram
    participant P as PipelineIngestao
    participant T as llama-server (tokenizador)
    participant E as llama-server (embedding, :8084)
    participant R as RepositorioDocumentos
    participant N as Neo4j

    P->>P: ler_documento (UTF-8, normaliza quebras de linha)
    P->>P: id = SHA-256 do texto
    P->>R: documento_existe(id)
    R->>N: MATCH (d:Documento {id}) RETURN count
    alt já existe e forcar = False
        P-->>P: status "ignorado"
    else novo ou forcar = True
        P->>T: tokenizar o texto
        P->>P: dividir_em_chunks (1024 tokens fixos)
        P->>E: gerar um vetor por chunk
        P->>R: salvar(documento, chunks)
        R->>N: transação única (ver abaixo)
        P-->>P: status "ingerido"
    end
```

Status possíveis: `ingerido`, `ignorado` (mesmo conteúdo já no banco), `vazio` (arquivo sem texto) e `erro`.

### O que `salvar` faz dentro da transação

1. Apaga os documentos com o mesmo `id` ou o mesmo `caminho`, e os chunks deles.
2. Cria o `:Documento` com `n_caracteres`, `n_chunks` e `ingerido_em = datetime()`.
3. Para cada lote de 50 chunks, cria `(:Chunk)` ligado por `TEM_CHUNK` e grava o vetor com `db.create.setNodeVectorProperty`.
4. Liga os chunks em ordem com `PROXIMO`.

Se qualquer passo falhar, nada é gravado.

### Exemplo

Um arquivo `manual.md` de 2.500 tokens vira 3 chunks (1024 + 1024 + 452):

```
(Documento manual.md) -TEM_CHUNK-> (Chunk 0) -PROXIMO-> (Chunk 1) -PROXIMO-> (Chunk 2)
                      -TEM_CHUNK-> (Chunk 1)
                      -TEM_CHUNK-> (Chunk 2)
```

Se `manual.md` for editado e enviado de novo, o `id` muda (o conteúdo mudou), mas o `caminho` é o mesmo. O passo 1 apaga a versão antiga antes de gravar a nova.

## 2. Busca

```mermaid
flowchart TD
    Q[Pergunta] --> EMB["Embedding da pergunta<br/>(com instrução de consulta)"]
    Q --> LUC["escapar_lucene<br/>(termos sem operadores)"]
    EMB --> V["buscar_vetorial<br/>índice chunk_embedding"]
    LUC --> B["buscar_textual<br/>índice chunk_texto (BM25)"]
    V --> RRF["Fusão RRF<br/>(até 100 candidatos)"]
    B --> RRF
    RRF --> RR["Reranker rápido 0.6B<br/>(top 20)"]
    RR --> RD["Reranker denso 8B<br/>(top 10)"]
    RD --> OUT["Chunks para o agente de chat"]
```

A camada `dados/` cuida só das duas caixas de busca (`buscar_vetorial` e `buscar_textual`). Fusão e rerank ficam em `backend/busca`.

### Como cada consulta funciona

**Vetorial**

```cypher
CYPHER 25 MATCH (c:Chunk)
SEARCH c IN (VECTOR INDEX chunk_embedding FOR $vetor LIMIT $k) SCORE AS score
OPTIONAL MATCH (d:Documento)-[:TEM_CHUNK]->(c)
RETURN c.id, c.documento_id, d.nome, c.indice, c.texto, c.n_tokens, score
```

**Textual**: igual, trocando por `FULLTEXT INDEX chunk_texto FOR $consulta`. Antes de ir ao banco, a pergunta passa por `escapar_lucene`:

| Entrada | Consulta enviada |
|---|---|
| `Qual é o banco?` | `qual é o banco\?` |
| `  muitos   espaços \n` | `muitos espaços` |
| só espaços | (vazia, devolve lista vazia sem consultar) |

### Por que a fusão é por posição (RRF)

Os dois scores não são comparáveis: o vetorial está entre 0 e 1 e o BM25 não tem teto. O RRF ignora o valor e usa só a posição de cada chunk em cada lista (`1 / (k + posição)`, com `k = 60`). Um chunk que aparece nas duas listas soma os dois valores e sobe no ranking.

### Quando um serviço está fora do ar

A busca continua com o que estiver disponível e anota o motivo em `ResultadoBusca.avisos`:

| Serviço fora | Resultado |
|---|---|
| Embedding | Só BM25. |
| Reranker rápido | O denso recebe os 20 melhores do RRF. |
| Reranker denso | Vale a ordem do reranker rápido. |
| Os dois rerankers | Vale a ordem do RRF. |
| Neo4j | A busca falha. |

## 3. Outras operações do repositório

| Método | Uso |
|---|---|
| `listar()` | Aba Documentos: lista todos, do mais recente ao mais antigo. |
| `obter(id)` | Metadados de um documento, ou `None`. |
| `remover(documento_id=..., caminho=...)` | Botão de excluir. Apaga o documento e os chunks. Exige pelo menos um critério. |
| `contar_chunks(id)` | Confere quantos chunks um documento tem. |
| `total_chunks()` (buscador) | Detecta banco vazio antes de buscar. |
