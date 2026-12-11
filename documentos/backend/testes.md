# Testes

Os testes ficam na pasta `testes/` e rodam com pytest a partir da raiz do projeto.

| Grupo | Pasta | Como funciona |
| --- | --- | --- |
| Unitários | `testes/unit/` | Usam servidores e bancos falsos. Rodam em segundos e não precisam de nenhum serviço no ar. |
| Integração | `testes/integracao/` | Usam o Neo4j, o llama.cpp e o Ollama reais. Se um serviço estiver fora do ar, os testes que dependem dele são pulados. Cada teste grava dados próprios e os apaga no final. |

## Unitários

| Arquivo | O que confere |
| --- | --- |
| `test_chunker.py` | Trechos de tamanho fixo, reconstrução exata do texto e cortes sem quebrar caracteres. |
| `test_clientes_llama.py` | Tokenizador e cliente de embedding: lotes, ordem, dimensão e erros. |
| `test_leitores_config.py` | Leitura de texto, listagem de pastas e configurações. |
| `test_leitores_formatos.py` | Extração de PDF, DOCX e CSV, inclusive arquivos corrompidos e Excel em Windows-1252. |
| `test_pipeline.py` | Pipeline de ingestão: trechos, duplicatas, arquivo vazio e falhas. |
| `test_documentos.py` | Nome seguro, limites, substituição, duplicata, restauração da pasta e remoção. |
| `test_busca.py` | RRF, escape do Lucene, cliente de rerank, cascata 100 → 20 → 10, modo demo e cada caso de modelo fora do ar. |
| `test_chatbot.py` | Detecção de idioma, montagem do prompt, limite de contexto, cliente do Ollama, histórico e agente. |
| `test_api.py` | Contrato das rotas de chat, modelos, saúde e documentos, com os códigos de erro. |
| `test_docstrings.py` | Exige que toda função do backend tenha a docstring NumPy completa: descrição, parâmetros e retorno. |
| `test_instalacao.py` | Instalador e a conferência de que toda biblioteca importada está no arquivo de dependências. |
| `test_sinter_*.py` | Regras, geoprocessamento, serviço e rotas do pré-validador. |

## Integração

| Arquivo | O que confere |
| --- | --- |
| `test_neo4j_repositorio.py` | Esquema, gravação, busca vetorial e textual, substituição e remoção no banco real. |
| `test_ingestao_e2e.py` | Do arquivo ao Neo4j com o tokenizador e o embedding reais. |
| `test_busca_integracao.py` | Busca completa com os dois rerankers (pulada quando o 8B está desligado). |
| `test_rerank_demo_integracao.py` | Fluxo do modo demo com o 0.6B real, inclusive com ele fora do ar. |
| `test_chatbot_integracao.py` | Respostas em português para perguntas em português, inglês e espanhol, o RAG completo e a API. |
| `test_documentos_integracao.py` | Envio de DOCX, PDF e CSV pela API real, texto extraído, vetores, busca, chat, substituição e remoção. |
| `test_frontend_integracao.py` | Sobe a API e o Vite e faz, pelo proxy, o mesmo caminho da tela. Também confere build e lint do frontend. |
| `test_sinter_neo4j.py` | Persistência do pré-validador no banco real. |

## Apoio

| Arquivo | Uso |
| --- | --- |
| `testes/check_servicos.py` | Verificação rápida de que cada serviço responde de verdade, não só que a porta está aberta. |
| `testes/arquivos_teste.py` | Gera PDF e DOCX mínimos para os testes, sem bibliotecas externas. |
| `testes/unit/sinter_falsos.py` | Dublês usados pelos testes do Sinter. |
| `testes/test_memory.py` | Teste antigo da prova de conceito de memória. |

## Qualidade de código

Além dos testes, o projeto usa o ruff para lint e formatação, com linhas de até 100 caracteres e docstrings no padrão NumPy. Na última verificação completa, os 385 testes passaram. Os 2 pulados dependem do reranker 8B.
