# Frontend

Interface web da base de conhecimento: ingestão de documentos, chat com os dados e um mapa com os fatos geográficos extraídos. Construída com React 19 e Vite.

## Requisitos

- Node.js 20 ou superior (testado com a versão LTS mais recente)
- Backend rodando em `http://localhost:8000` (veja o proxy abaixo)

## Instalação

```bash
cd frontend
npm install
```

No Windows, se o `npm` não for reconhecido logo após instalar o Node.js, feche e reabra o terminal para carregar o PATH.

## Scripts

| Comando | O que faz |
| --- | --- |
| `npm run dev` | Servidor de desenvolvimento em `http://localhost:5173` com hot reload |
| `npm run build` | Gera a versão de produção em `dist/` |
| `npm run preview` | Serve localmente o conteúdo de `dist/` |
| `npm run lint` | Lint com [oxlint](https://oxc.rs) |

## Estrutura

```
frontend/
├─ src/
│  ├─ main.jsx        # ponto de entrada do React
│  ├─ App.jsx         # barra superior com as três abas
│  ├─ api.js          # cliente HTTP e contrato com o backend
│  ├─ Documents.jsx   # aba de ingestão e listagem de documentos
│  ├─ Chat.jsx        # componente de chat (reutilizável)
│  ├─ SinterView.jsx  # aba Mapa: pré-validador Sinter (importação, mapa, assistente)
│  ├─ SinterView.css  # estilos da aba Mapa
│  ├─ App.css         # estilos da aplicação
│  └─ index.css       # tokens de tema (claro/escuro) e base
├─ vite.config.js     # config do Vite e proxy /api
└─ package.json
```

## Abas

- **Documentos** — ingestão por arrastar-e-soltar ou seleção de arquivos. Aceita PDF, DOCX e CSV, com limite de 10 documentos por sessão (barra de capacidade). Permite remover documentos.
- **Chatbot** — conversa com os dados. Seletor de modelo (preenchido a partir dos modelos carregados no llama.cpp), histórico salvo no `localStorage` e botão "Ver contexto" para inspecionar os trechos usados em cada resposta.
- **Mapa (Pré-validador Sinter)**: funcionalidade separada do RAG, em três colunas.
  - À esquerda: importação do `cadastro_imobiliario.csv`, do `lotes.geojson` e, opcionalmente, do CSV original como evidência (o nome com "original" ou "referência" identifica esse arquivo). Abaixo fica a lista de imóveis com o filtro por status.
  - No centro: mapa (Leaflet + OpenStreetMap) com os lotes coloridos por status. O lote selecionado fica em destaque, e o rodapé mostra os contadores de pendências e alertas.
  - À direita: assistente de revisão. "Como resolver?" explica a pendência e cita a fonte. Os campos "valor conferido" e "fonte" alimentam "Confirmar e revalidar", e o histórico de correções aparece logo abaixo. Também há perguntas livres, restritas a temas jurídicos e normativos.

## Conexão com o backend

O Vite encaminha todas as chamadas `/api/*` para `http://localhost:8000` (configurado em `vite.config.js`). Para apontar para outro endereço, ajuste o `proxy` nesse arquivo.

O contrato esperado está documentado em `src/api.js`:

| Método | Rota | Descrição |
| --- | --- | --- |
| `GET` | `/api/documents` | Lista documentos: `[{ id, name, size }]` |
| `POST` | `/api/documents` | Upload multipart (campo `file`) |
| `DELETE` | `/api/documents/:id` | Remove um documento |
| `GET` | `/api/models` | Modelos do llama.cpp. Aceita o formato OpenAI `{ data: [{ id }] }`, `[{ name }]` ou `["nome"]` |
| `POST` | `/api/chat` | `{ model, message, session_id }` → `{ answer, context: [{ source, text }] }` |
| `POST` | `/api/importacoes` | Multipart: `cadastro` (CSV), `lotes` (GeoJSON), `referencia` (CSV, opcional) |
| `GET` | `/api/importacoes/:id/imoveis` | Imóveis, status, pendências, extensão e GeoJSON dos lotes |
| `PATCH` | `/api/importacoes/:id/imoveis/:inscricao` | `{ campo, valor, fonte }`: registra a correção e revalida |
| `POST` | `/api/assistente/explicar` | `{ importacao_id, inscricao, pendencia_id }`: explicação, próxima ação e fonte |
| `POST` | `/api/assistente/perguntar` | `{ importacao_id, inscricao, pergunta }`: só temas jurídicos |
| `GET` | `/api/assistente/status` | `{ online }` do modelo local |

Observações:

- O limite de 10 documentos é aplicado apenas no frontend; o backend também deve garanti-lo.
- O `model` enviado em `/api/chat` precisa coincidir com o `id` retornado pelo llama.cpp.
- Se `/api/models` falhar, o seletor mantém `ollmoe` como padrão.
