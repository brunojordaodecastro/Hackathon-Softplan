# Backend: visão geral

O backend é uma API FastAPI, na porta 8000, que atende as três abas do frontend. Tudo roda na máquina local: o Neo4j guarda os dados, o llama.cpp gera os vetores e faz o rerank, e o Ollama roda o modelo de chat.

| Aba do frontend | Parte do backend | O que faz |
| --- | --- | --- |
| Documentos | `backend/ingestao` + `dados` | Lê PDF, DOCX e CSV, divide em trechos de 1024 tokens, gera os vetores e grava no Neo4j. |
| Chatbot | `backend/busca` + `backend/chatbot` | Busca os trechos mais relevantes, reordena com o reranker e responde em português com o OLMoE. |
| Mapa | `backend/sinter` | Pré-validador Sinter: importa o cadastro e os lotes, valida pelas regras e ajuda a corrigir. |

As três partes compartilham a mesma API (`backend/api`) e o mesmo Neo4j, mas cada uma usa rótulos próprios no grafo.

## Documentos desta pasta

| Arquivo | Conteúdo |
| --- | --- |
| [estrutura.md](estrutura.md) | Pastas e arquivos do backend e o papel de cada um. |
| [fluxo-ingestao.md](fluxo-ingestao.md) | Do arquivo enviado até os trechos e vetores no Neo4j. |
| [fluxo-busca.md](fluxo-busca.md) | Busca híbrida (vetor + BM25), fusão e rerank em cascata. |
| [fluxo-chatbot.md](fluxo-chatbot.md) | Montagem do prompt, limite de contexto e garantia do português. |
| [fluxo-sinter.md](fluxo-sinter.md) | Importação, validação, correção e assistente da aba Mapa. |
| [api.md](api.md) | Rotas, o que cada uma recebe e devolve e os códigos de erro. |
| [dados-neo4j.md](dados-neo4j.md) | Modelo do grafo, rótulos, relacionamentos e índices. |
| [configuracao.md](configuracao.md) | Serviços, portas e variáveis do `.env`. |
| [decisoes.md](decisoes.md) | Ideias por trás do desenho, trocas feitas e limitações conhecidas. |
| [testes.md](testes.md) | Como os testes estão organizados e o que cada grupo cobre. |

## Serviços que precisam estar no ar

| Serviço | Porta | Papel |
| --- | --- | --- |
| Neo4j | 7687 | Banco de grafos: documentos, trechos, vetores e dados do Sinter. |
| llama.cpp, embedding Qwen3-Embedding-8B | 8084 | Vetores de 4096 dimensões e contagem de tokens. |
| llama.cpp, reranker Qwen3-Reranker-0.6B | 8083 | Primeiro filtro da busca (o único usado no modo demo). |
| llama.cpp, reranker Qwen3-Reranker-8B | 8082 | Filtro denso, desligado no modo demo. |
| Ollama, OLMoE-1B-7B | 11434 | Respostas do chatbot e explicações do assistente do Sinter. |
| API FastAPI | 8000 | Ponto de entrada do frontend (o Vite encaminha `/api` para cá). |

## Princípios gerais

- **Cada etapa degrada sem derrubar o sistema.** Se o embedding cai, a busca usa só BM25. Se um reranker cai, vale a ordem anterior. Se a busca falha, o chat responde sem trechos e avisa. O motivo sempre volta em `warnings`.
- **O código decide e o modelo explica.** No RAG, o reranker ordena e o modelo só redige a resposta. No Sinter, as regras dizem se o imóvel passa, e o modelo só explica a pendência.
- **Nada fica pela metade no banco.** A gravação de um documento roda numa única transação. Se a ingestão falha, a pasta de arquivos volta ao estado anterior.
- **Todo dado de configuração vem do `.env`.** O código tem valores padrão e não guarda senhas.
