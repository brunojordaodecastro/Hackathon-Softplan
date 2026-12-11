# Fluxo das abas Documentos e Chatbot (RAG)

## Documentos

```mermaid
sequenceDiagram
    actor U as Usuário
    participant D as Documents.jsx
    participant A as API (FastAPI)
    participant N as Neo4j
    U->>D: escolhe ou arrasta arquivos
    D->>D: confere extensão (PDF/DOCX/CSV) e limite de 10
    loop um arquivo por vez
        D->>A: POST /api/documents (multipart, campo file)
        A->>A: extrai texto, divide em trechos, gera embeddings
        A->>N: grava :Documento e :Chunk
        A-->>D: 201 (novo) ou 200 (mesmo conteúdo já existia)
    end
    D->>A: GET /api/documents
    A-->>D: lista atualizada
```

- Ao abrir a aba, o componente carrega `GET /api/documents`.
- Arquivos recusados aparecem juntos numa mensagem de erro, com o motivo de cada um:
  - formato não permitido;
  - limite de documentos;
  - erro do backend (413 para arquivo grande demais, 409 para limite atingido, 503 para serviço fora do ar).
- "Remover" chama `DELETE /api/documents/{id}`, que apaga do Neo4j e da pasta `documentos/`.

## Chatbot

```mermaid
sequenceDiagram
    actor U as Usuário
    participant C as Chat.jsx
    participant A as API
    participant B as Busca (Neo4j + rerank)
    participant O as Ollama
    C->>A: GET /api/models (ao abrir)
    U->>C: digita a pergunta
    C->>A: POST /api/chat {model, message, session_id}
    A->>B: busca vetorial + BM25, fusão e rerank
    A->>O: prompt com os trechos
    O-->>A: resposta
    A-->>C: {answer, context, warnings, ...}
    C->>C: mostra a resposta e guarda no localStorage
```

- `session_id` é criado uma vez e guardado no navegador. O backend usa esse id para lembrar os últimos turnos da conversa.
- "Ver contexto" abre os trechos (`context`) que embasaram a resposta.
- Se o modelo pedido não existir, o backend usa o modelo padrão.
- "Limpar histórico" apaga só o histórico do navegador.
