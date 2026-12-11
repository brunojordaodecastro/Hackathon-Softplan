# Rotas da API

Todas as rotas começam com `/api`. Os erros voltam com um campo `detail` contendo a mensagem, que o frontend mostra ao usuário.

## Saúde e modelos

| Rota | O que faz | Devolve |
| --- | --- | --- |
| `GET /api/health` | Testa cada serviço usado pelo chat. | Se está tudo ok e o estado de embedding, reranker rápido, reranker denso (só no modo completo), chat e Neo4j. |
| `GET /api/models` | Lista os modelos de chat do Ollama. | O modelo padrão primeiro. Modelos de embedding e rerank ficam fora. Se o Ollama não responder, devolve só o padrão. |

## Chatbot

| Rota | Recebe | Devolve |
| --- | --- | --- |
| `POST /api/chat` | Mensagem (até 4.000 caracteres), modelo (opcional) e id da sessão (opcional). | Resposta, trechos usados (fonte, texto e nota), modelo, avisos, tempos e quantidade de trechos recuperados. |

| Código | Quando |
| --- | --- |
| 422 | Mensagem vazia ou longa demais. |
| 503 | Ollama fora do ar ou modelo indisponível. |

## Documentos

| Rota | Recebe | Devolve |
| --- | --- | --- |
| `GET /api/documents` | Nada. | Lista com id, nome, tamanho, data de envio e quantidade de trechos, do mais recente ao mais antigo. |
| `POST /api/documents` | Um arquivo no campo `file`. | O documento gravado: 201 se novo, 200 se o mesmo conteúdo já existia. |
| `DELETE /api/documents/{id}` | O id do documento. | Resposta vazia (204). |

| Código | Quando |
| --- | --- |
| 422 | Formato não aceito, arquivo vazio, corrompido ou sem texto. |
| 413 | Arquivo maior que o limite (20 MB). |
| 409 | Limite de documentos atingido (10). |
| 404 | Documento não encontrado na remoção. |
| 503 | Embedding, tokenizador ou Neo4j fora do ar. |

## Pré-validador Sinter

| Rota | O que faz |
| --- | --- |
| `POST /api/importacoes` | Recebe o CSV do cadastro, o GeoJSON dos lotes e, opcionalmente, o CSV de referência. Cruza, valida e grava. |
| `GET /api/importacoes/{id}/imoveis` | Imóveis com status, pendências, referência ao mapa e histórico. Também devolve os contadores e os lotes para desenhar no mapa. |
| `PATCH /api/importacoes/{id}/imoveis/{inscricao}` | Registra uma correção confirmada e revalida o imóvel. |
| `POST /api/assistente/explicar` | Explica uma pendência do validador. |
| `POST /api/assistente/perguntar` | Pergunta livre, só sobre temas jurídicos. |
| `GET /api/assistente/status` | Diz se o modelo local está no ar. |

O formato detalhado das respostas do Sinter está em `documentos/frontend/api.md`.

## Como a API começa

Ao subir, a API lê o `.env`, conecta no Neo4j, cria os índices que faltarem e monta a busca, o agente, a gestão de documentos e o pré-validador. Se o Neo4j não responder nesse momento, a API sobe mesmo assim. O problema aparece na rota de saúde e nas rotas que dependem do banco. Ao encerrar, a conexão com o Neo4j é fechada.
