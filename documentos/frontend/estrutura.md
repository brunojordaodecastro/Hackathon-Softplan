# Estrutura do frontend

```
frontend/
├─ index.html            # página única (lang pt-BR)
├─ vite.config.js        # Vite + proxy /api -> 127.0.0.1:8000
├─ package.json
└─ src/
   ├─ main.jsx           # ponto de entrada; importa a fonte Sora e o index.css
   ├─ App.jsx            # cabeçalho escuro, abas e troca de conteúdo
   ├─ api.js             # todas as chamadas HTTP ao backend
   ├─ format.js          # formatação: data, tamanho, plural, status
   ├─ icons.jsx          # ícones SVG e o StatusIcon
   ├─ index.css          # tokens do guia visual e estilos base
   ├─ App.css            # cabeçalho, cards, botões, tags e abas Documentos/Chatbot
   ├─ Documents.jsx      # aba Documentos
   ├─ Chat.jsx           # aba Chatbot
   ├─ SinterView.jsx     # aba Mapa: orquestra os quatro painéis abaixo
   ├─ SinterView.css     # estilos da aba Mapa
   └─ sinter/
      ├─ ImportacaoPanel.jsx    # seleção e envio dos arquivos
      ├─ ListaImoveis.jsx       # lista com filtro por status
      ├─ MapaCadastral.jsx      # mapa Leaflet, painel de números e rodapé
      └─ AssistenteRevisao.jsx  # diagnóstico, explicação, correção e perguntas
```

## Componentes

### `App.jsx`
- Guarda a aba ativa (`documents`, `chat` ou `map`).
- Mostra o cabeçalho escuro. Na aba Mapa, a segunda linha traz as regras, os dados e a data da importação, que o `SinterView` informa pelo callback `onInfo`.
- Renderiza as três abas ao mesmo tempo e esconde as inativas com `hidden`.

### `api.js`
É a única porta de saída para o backend.
- `request()` trata os erros do FastAPI, que vêm no formato `{ detail }`.
- `importarSinter()` usa `XMLHttpRequest` em vez de `fetch`, porque precisa mostrar o progresso do envio.
- Detalhes das rotas em [api.md](api.md).

### `Documents.jsx`
- Lista os documentos, envia (por botão ou arrastar e soltar) e remove.
- Barra de capacidade com o uso dos 10 espaços.
- Recusa no navegador as extensões que não são PDF, DOCX ou CSV, e o que passar do limite.

### `Chat.jsx`
- Chat genérico: recebe `storageKey`, `sessionKey`, `title` e `onResult` como props.
- Seletor de modelo, preenchido por `GET /api/models`.
- Histórico salvo no `localStorage` e "Ver contexto" com os trechos usados em cada resposta.

### `SinterView.jsx`
É o estado central da aba Mapa:
- `importacaoId` e `dados`, a resposta de `GET /api/importacoes/{id}/imoveis`;
- `selecionado`, o imóvel em revisão;
- `foco`, o pedido para o mapa voar até um lote;
- `status`, se o Ollama está online e qual o modelo, verificado a cada 30 segundos.

Também monta dois índices:
- `porId`: identificador para imóvel;
- `porLote`: geolot para a lista de unidades. É ele que permite várias inscrições no mesmo polígono.

Por fim, decide a seleção:
- **Clique na lista:** seleciona o imóvel e pede o foco no mapa.
- **Clique no lote:** escolhe a unidade já selecionada, senão a primeira com problema, senão a primeira do lote.

### `sinter/ImportacaoPanel.jsx`
- Classifica os arquivos escolhidos pelo nome e pela extensão:
  - `.geojson` ou `.json` viram os lotes;
  - o CSV com "original" ou "refer" no nome vira a referência;
  - o outro CSV vira o cadastro;
  - qualquer arquivo com "gabarito" no nome é ignorado.
- Importa sozinho assim que tem cadastro e lotes, mostrando o progresso do envio e depois "Validando no backend…".
- Oferece "Trocar cadastro e referência" quando o palpite pelo nome estiver errado.

### `sinter/ListaImoveis.jsx`
- Filtros: Com pendência, Alerta de mapa, Passou nas regras testadas e Todos. Com pendências, abre no filtro "Com pendência".
- O imóvel selecionado continua visível mesmo fora do filtro, e a lista rola até ele.
- É recriado a cada importação (`key` = id da importação), para escolher o filtro inicial de novo.

### `sinter/MapaCadastral.jsx`
- Desenha um `Polygon` por lote, com a cor do status agregado.
- Mostra um marcador "!" nos lotes que impedem o CIB ou estão em revisão.
- Com o mapa afastado (zoom abaixo de 16), mostra também um ponto clicável em cada lote.
- Controles próprios: +, − e "voltar à extensão da base".
- Painel de números: % prontos, em revisão de mapa e impedem o CIB. Rodapé com contadores e legenda.
- Quando o imóvel selecionado não tem polígono, mostra o aviso "lote sem geometria".

### `sinter/AssistenteRevisao.jsx`
- Cartão do imóvel, com chips para trocar entre as unidades do mesmo lote.
- Um diagnóstico por pendência: regra, campo, valor atual, ação e fonte.
- Formulário de correção. Ele é do tipo "valor" (valor e fonte) ou "remover" (retirar o valor) nas regras `TERR-002`, `TERR-003` e `TERR-004`.
- Conversa por imóvel, com explicações, revalidações e perguntas livres.
- Histórico de correções gravado no banco.

### `format.js` e `icons.jsx`
- `format.js`:
  - `formatarDataHora` ("11 dez 2026 · 14:32");
  - `plural`;
  - `formatarTamanho`;
  - `valorLegivel`: `null` vira "coluna ausente no arquivo" e `''` vira "vazio";
  - `rotuloImovel`;
  - o mapa `STATUS`, com rótulo e tom de cada status.
- `icons.jsx`: ícones SVG de traço e o `StatusIcon`, que sempre leva um texto alternativo junto da cor.
