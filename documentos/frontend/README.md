# Frontend: visão geral

Interface web do projeto, em React 19 com Vite. Ela tem três abas na barra superior:

| Aba | Componente | O que faz |
| --- | --- | --- |
| Documentos | `Documents.jsx` | Envia PDF, DOCX e CSV (até 10) para a ingestão do RAG. |
| Chatbot | `Chat.jsx` | Conversa com os documentos ingeridos e mostra os trechos usados. |
| Mapa | `SinterView.jsx` + `sinter/` | Pré-validador Sinter: importa o cadastro e os lotes, mostra as pendências no mapa e ajuda a corrigir. |

Documentos desta pasta:

| Arquivo | Conteúdo |
| --- | --- |
| [estrutura.md](estrutura.md) | Pastas, arquivos e o papel de cada componente. |
| [fluxo-documentos-chat.md](fluxo-documentos-chat.md) | Fluxo das abas Documentos e Chatbot. |
| [fluxo-mapa.md](fluxo-mapa.md) | Fluxo completo da aba Mapa: importação, seleção, explicação, correção. |
| [api.md](api.md) | Rotas do backend que o frontend chama e o formato das respostas. |
| [visual.md](visual.md) | Identidade visual aplicada (guia Softplan): tokens, fonte e formas. |

## Como rodar

```powershell
cd frontend
npm install      # primeira vez (o instalar.bat já faz isso)
npm run dev      # http://localhost:5173
```

O backend precisa estar em `http://127.0.0.1:8000`. O Vite encaminha tudo que começa com `/api` para lá. O proxy está em `vite.config.js`, e a variável `API_URL` troca o destino.

| Comando | Função |
| --- | --- |
| `npm run dev` | Servidor de desenvolvimento com recarga automática |
| `npm run build` | Versão de produção em `dist/` |
| `npm run lint` | Lint com oxlint |

## Dependências

| Pacote | Uso |
| --- | --- |
| `react`, `react-dom` | Interface |
| `leaflet`, `react-leaflet` | Mapa (OpenStreetMap, sem chave de API) |
| `@fontsource-variable/sora` | Fonte Sora embutida, funciona offline |

## Decisões gerais

- **As abas ficam montadas o tempo todo.** A troca de aba só esconde o conteúdo com `hidden`, então o estado do chat e do mapa não se perde. Por isso o mapa recalcula o tamanho (`invalidateSize`) quando a aba Mapa aparece.
- **Não há biblioteca de estado nem de rotas.** O estado fica nos componentes, e o `App.jsx` só controla a aba ativa.
- **O que fica salvo no navegador** (`localStorage`):
  - o histórico do Chatbot (`chat-history`) e o id da sessão (`session-id`);
  - o id da última importação do Mapa (`sinter-importacao`). Se essa importação tiver sido apagada do banco, a aba volta ao estado vazio.
- **Toda validação de negócio fica no backend.** O frontend só confere a extensão dos arquivos e o limite de 10 documentos, para avisar cedo.
