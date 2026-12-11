# Configuração

Toda a configuração vem do arquivo `.env` na raiz do projeto. O `.env.example` traz o modelo, com uma senha de exemplo. O `.env` real fica fora do Git.

## Neo4j

| Variável | Significado |
| --- | --- |
| `NEO4J_URI` | Endereço Bolt do banco (porta 7687). |
| `NEO4J_USER`, `NEO4J_PASSWORD` | Credenciais. Obrigatórias. |
| `NEO4J_DATABASE` | Banco a usar. Opcional, o padrão é o banco principal. |

## Modelos no llama.cpp

| Variável | Significado | Padrão |
| --- | --- | --- |
| `EMBEDDING_URL` | Servidor de embedding, que também conta os tokens. | porta 8084 |
| `EMBEDDING_DIM` | Dimensão dos vetores. | 4096 |
| `RERANK_FAST_URL` | Reranker 0.6B. | porta 8083 |
| `RERANK_DENSE_URL` | Reranker 8B. | porta 8082 |

## Ingestão

| Variável | Significado | Padrão |
| --- | --- | --- |
| `CHUNK_TOKENS` | Tamanho de cada trecho. | 1024 |
| `EMBEDDING_LOTE` | Trechos por pedido de embedding. | 4 |
| `LLAMA_TIMEOUT_S` | Tempo máximo das chamadas ao llama.cpp. | 300 s |
| `DOCUMENTOS_DIR` | Pasta dos arquivos enviados. | `documentos/` |
| `DOCUMENTOS_MAX` | Máximo de documentos. | 10 |
| `DOCUMENTOS_MAX_MB` | Tamanho máximo por arquivo. | 20 MB |

## Busca

| Variável | Significado | Padrão |
| --- | --- | --- |
| `BUSCA_CANDIDATOS` | Trechos recuperados do Neo4j. | 100 |
| `BUSCA_TOP_RAPIDO` | Trechos que o 0.6B repassa ao 8B (modo completo). | 20 |
| `BUSCA_TOP_FINAL` | Trechos entregues ao agente. | 10 |
| `BUSCA_USAR_DENSO` | Liga o reranker 8B. O valor `false` é o modo demo. | `true` no código, `false` no `.env` |
| `BUSCA_RRF_K` | Constante da fusão RRF. | 60 |
| `EMBEDDING_INSTRUCAO` | Instrução colocada antes da pergunta no embedding. Vazia desliga. | a recomendada pelo Qwen3 |
| `RERANK_TIMEOUT_S` | Tempo máximo de cada rerank. | 1800 s |

A cascata precisa respeitar a ordem: trechos finais ≤ repassados ao 8B ≤ candidatos.

## Chatbot

| Variável | Significado | Padrão |
| --- | --- | --- |
| `OLLAMA_URL` | Endereço do Ollama. | porta 11434 |
| `CHAT_MODEL` | Modelo de chat padrão. | OLMoE-1B-7B-0125-Instruct Q4_K_M |
| `CHAT_NUM_CTX` | Janela de contexto pedida ao modelo. | 4096 |
| `CHAT_MAX_TOKENS` | Limite de tokens da resposta. | 512 |
| `CHAT_TEMPERATURA` | Temperatura. | 0,2 |
| `CHAT_CHARS_POR_TOKEN` | Estimativa usada para caber o contexto. | 2,5 |
| `CHAT_HISTORICO_TURNOS` | Perguntas anteriores que entram no prompt. | 3 |
| `CHAT_TIMEOUT_S` | Tempo máximo de cada resposta. | 600 s |

## Cuidados

- Os servidores do llama.cpp e o Neo4j, quando iniciados por um terminal do editor, caem se o editor fechar. O Ollama roda por conta própria.
- Com os quatro modelos carregados, a memória livre da máquina de 32 GB chegou a cerca de 3 GB. O reranker 8B é o primeiro candidato a ficar desligado.
- Mudar `EMBEDDING_DIM` ou o modelo de embedding exige recriar o índice vetorial e reingerir os documentos.
