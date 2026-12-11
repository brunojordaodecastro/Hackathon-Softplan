# Frontend

Interface do pré-validador Sinter, em React 19, Vite e react-leaflet. Segue o guia visual da
Softplan (fonte Sora via `@fontsource-variable/sora`, cores e botões do guia).

## Requisitos

- Node.js 20.19 ou superior
- Backend rodando em `http://127.0.0.1:8000` (o Vite encaminha `/api` para lá)

## Scripts

| Comando | O que faz |
| --- | --- |
| `npm run dev` | Servidor de desenvolvimento em `http://localhost:5173` |
| `npm run build` | Versão de produção em `dist/` |
| `npm run lint` | Lint com oxlint |

## Estrutura

```
src/
├─ App.jsx          # layout (cabeçalho e colunas 21/53/26) e sincronização lista ↔ mapa ↔ chat
├─ ImportPanel.jsx  # seleção ou arraste de imoveis.csv e lotes.geojson, progresso e erros
├─ PropertyList.jsx # lista de imóveis com filtro "Com pendência"
├─ MapView.jsx      # Leaflet + OpenStreetMap, polígonos dos lotes, zoom e extensão da base
├─ Chat.jsx         # assistente de revisão: diagnóstico, correção e perguntas ao Ollama
├─ api.js           # cliente HTTP e contrato com o backend
├─ format.js        # datas, plurais e rótulos de status
└─ icons.jsx        # ícones SVG
```

## Comportamento

- Clicar num lote (polígono ou marcador) seleciona o imóvel e abre o diagnóstico no chat na hora.
  A explicação do Ollama chega depois e fica presa à inscrição que a pediu.
- Clicar numa linha da lista enquadra o lote. Imóvel sem polígono abre no chat sem mover o mapa.
- Na escala da base inteira os lotes têm poucos pixels; por isso cada lote ganha um ponto clicável
  dentro do próprio polígono até o zoom 16. Lotes com pendência usam um marcador vermelho com "!".
- "Confirmar e revalidar" envia a edição; em caso de erro o valor digitado é mantido.
