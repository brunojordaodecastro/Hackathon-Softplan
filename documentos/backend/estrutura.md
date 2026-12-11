# Estrutura de pastas e arquivos

## `dados/`: acesso ao Neo4j

| Arquivo | Papel |
| --- | --- |
| `conexao.py` | Lê as credenciais do `.env`, cria o driver e testa a conexão. A senha não aparece em logs. |
| `esquema.py` | Cria as constraints e os índices (vetorial e full-text) e confere se a dimensão do índice bate com a do modelo. |
| `modelos.py` | Estruturas de dados: documento, trecho, trecho encontrado numa busca e documento armazenado. |
| `repositorio.py` | Grava, lista, consulta e remove documentos e seus trechos. Cada gravação é uma transação só. |
| `busca.py` | Consultas de busca vetorial e textual (BM25) com a cláusula `SEARCH` do Cypher 25. Também escapa a pergunta para a sintaxe do Lucene. |

## `backend/ingestao/`: aba Documentos

| Arquivo | Papel |
| --- | --- |
| `leitores.py` | Extrai o texto de TXT, MD, PDF, DOCX e CSV e calcula o id do documento (SHA-256 do texto). |
| `tokenizador.py` | Conta os tokens no próprio servidor de embedding, para medir "1024 tokens" como o modelo mede. |
| `chunker.py` | Corta o texto em trechos fixos de 1024 tokens, sem sobreposição e sem quebrar caracteres acentuados ou emojis. |
| `embeddings.py` | Pede os vetores ao llama.cpp em lotes e confere quantidade, ordem e dimensão da resposta. |
| `pipeline.py` | Junta as etapas: ler, pular se já existe, tokenizar, cortar, vetorizar e gravar. |
| `documentos.py` | Gestão dos arquivos enviados pelo frontend: nome seguro, limites, substituição, duplicatas e remoção. |
| `config.py` | Parâmetros da ingestão (URL do embedding, dimensão, tamanho do trecho, lote, timeout). |
| `__main__.py` | Linha de comando para ingerir uma pasta ou um arquivo sem passar pela API. |

## `backend/busca/`: recuperação dos trechos

| Arquivo | Papel |
| --- | --- |
| `servico.py` | A cascata: busca vetorial + BM25, fusão RRF, reranker 0.6B e, se ligado, reranker 8B. |
| `fusao.py` | Reciprocal Rank Fusion: junta listas de escalas diferentes usando só a posição. |
| `rerank.py` | Cliente dos rerankers do llama.cpp, com verificação de saúde e de índices devolvidos. |
| `config.py` | Tamanhos da cascata (100, 20, 10), modo demo e instrução de consulta do Qwen3. |
| `fabrica.py` | Monta o serviço com os clientes reais. |
| `__main__.py` | Linha de comando para testar uma pergunta e ver as notas de cada etapa. |

## `backend/chatbot/`: aba Chatbot

| Arquivo | Papel |
| --- | --- |
| `agente.py` | Fluxo da resposta: busca, monta o prompt, chama o modelo e refaz se a resposta não vier em português. |
| `prompts.py` | Instruções em português, montagem numerada dos trechos e cálculo de quanto texto cabe no contexto. |
| `ollama.py` | Cliente do Ollama (chat sem streaming, lista de modelos, verificação de saúde). |
| `idioma.py` | Detector simples de idioma por palavras frequentes (português, espanhol e inglês). |
| `historico.py` | Memória das últimas perguntas de cada sessão, só em memória. |
| `config.py` | Modelo, janela de contexto, limite da resposta, temperatura e tamanho do histórico. |
| `fabrica.py` | Monta o agente com a busca e o Ollama reais. |
| `__main__.py` | Linha de comando para fazer uma pergunta e ver as fontes. |

## `backend/sinter/`: aba Mapa (pré-validador)

| Arquivo | Papel |
| --- | --- |
| `importacao.py` | Lê o CSV do cadastro imobiliário mantendo inscrição e geolot como texto. |
| `geo.py` | Lê o GeoJSON dos lotes, confere a geometria e calcula a área em metros (SIRGAS 2000 / UTM 22S). |
| `regras.py` | Carrega as regras, os domínios e o de-para municipal dos JSON e valida os campos cadastrais. |
| `regras/` | `regras_sinter.json`, `dominios_sinter.json` e `dominio_municipal.json`: as regras versionadas. |
| `servico.py` | Regras de negócio: importar, cruzar cadastro e lotes por geolot, validar, corrigir e revalidar. |
| `repositorio.py` | Grava e consulta importações, imóveis, lotes, referências e correções no Neo4j. |
| `assistente.py` | Explica pendências e responde perguntas jurídicas usando só as fontes recebidas. |
| `modelos.py` | Estruturas trocadas entre o serviço e o repositório. |

## `backend/api/`: entrada HTTP

| Arquivo | Papel |
| --- | --- |
| `app.py` | Cria a aplicação, monta as dependências ao iniciar e define as rotas de saúde, modelos, chat e documentos. |
| `rotas_sinter.py` | Rotas da aba Mapa: importações, correções e assistente. |
| `__main__.py` | Sobe o servidor na porta 8000. |

## Arquivos antigos

| Arquivo | Situação |
| --- | --- |
| `backend/memory.py` | Primeira prova de conceito de "memória do modelo" no Neo4j (rótulo `Memory`). Não é usada pelo fluxo atual. |
| `backend/embedder.py` | Cliente de embedding da prova de conceito. Foi substituído por `backend/ingestao/embeddings.py`. |
