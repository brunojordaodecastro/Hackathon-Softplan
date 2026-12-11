# Rotas do backend usadas pelo frontend

Todas as chamadas passam por `src/api.js` e vão para `/api`. O Vite encaminha esse prefixo para `127.0.0.1:8000`. Erros chegam como `{ "detail": "mensagem" }` e são mostrados ao usuário.

## Documentos e Chatbot

| Função em `api.js` | Método e rota | Envia | Recebe |
| --- | --- | --- | --- |
| `listDocuments` | `GET /api/documents` | — | `[{ id, name, size, uploaded_at, chunks }]` |
| `uploadDocument` | `POST /api/documents` | multipart `file` | documento (201 novo, 200 já existia) |
| `deleteDocument` | `DELETE /api/documents/{id}` | — | 204 |
| `listModels` | `GET /api/models` | — | `[{ name }]`, com o padrão primeiro |
| `sendChat` | `POST /api/chat` | `{ model, message, session_id }` | `{ answer, context: [{ source, text, score }], model, warnings, timings, retrieved }` |

## Pré-validador Sinter (aba Mapa)

| Função em `api.js` | Método e rota | Envia | Recebe |
| --- | --- | --- | --- |
| `importarSinter` | `POST /api/importacoes` | multipart `cadastro` (CSV), `lotes` (GeoJSON), `referencia` (CSV, opcional) | `{ id, imoveis, lotes, com_referencia, status, avisos }` |
| `listarImoveis` | `GET /api/importacoes/{id}/imoveis` | — | ver abaixo |
| `corrigirImovel` | `PATCH /api/importacoes/{id}/imoveis/{identificador}` | `{ campo, valor, fonte, observacao? }` | `{ imovel, correcao, resolvidas, novas }` |
| `explicarPendencia` | `POST /api/assistente/explicar` | `{ importacao_id, inscricao, pendencia_id }` | `{ pendencia, explicacao, proxima_acao, fonte, valor_sugerido, fonte_sugestao, dado_a_confirmar, context, model, warnings }` |
| `perguntarAssistente` | `POST /api/assistente/perguntar` | `{ importacao_id, inscricao, pergunta }` | `{ answer, context, model, warnings }` |
| `statusAssistente` | `GET /api/assistente/status` | — | `{ online }` |

### Resposta de `GET /api/importacoes/{id}/imoveis`

```jsonc
{
  "importacao": { "id", "criada_em", "arquivo_cadastro", "arquivo_lotes", "arquivo_referencia",
                  "municipio", "regras", "nao_verificados": ["cep", ...] },
  "contadores": { "imoveis", "lotes", "pendencias_cadastrais", "alertas_mapa", "avisos",
                  "status_pendente", "status_alerta", "status_passou" },
  "extensao": [oeste, sul, leste, norte],          // graus, EPSG:4326
  "imoveis": [ {
      "identificador", "inscricao_imobiliaria", "geolot", "linha",
      "status": "pendente | alerta | passou", "status_rotulo", "resumo",
      "enquadramento": { "tipo_imovel_sinter", "natureza", "descricao" },
      "campos": { "coluna": "valor como texto" },
      "pendencias": [ { "id", "regra", "campo", "campo_sinter", "rotulo", "valor_observado",
                        "severidade": "erro | alerta | aviso", "categoria": "cadastral | mapa",
                        "mensagem", "acao", "fonte": { "titulo", "url", "trecho" } } ],
      "nao_verificados": [...],
      "mapa": { "geolot", "bbox", "centro": [lon, lat], "tem_geometria", "valida", "area_m2" },
      "referencia": { "fonte", "linha" } | null,
      "correcoes": [ { "campo", "valor_anterior", "valor_novo", "fonte",
                       "status_antes", "status_depois", "criada_em" } ]
  } ],
  "mapa": { "type": "FeatureCollection",
            "features": [ { "geometry", "properties": { "geolot", "status", "imoveis": [...] } } ] }
}
```

### Como o frontend usa os campos

| Campo | Onde |
| --- | --- |
| `contadores` | Painel de números, rodapé do mapa e filtros da lista |
| `extensao` | Enquadramento inicial e botão "voltar à extensão" |
| `mapa.features[].properties.status` | Cor do lote e marcador "!" |
| `imoveis[].mapa.centro` | Posição do marcador e do ponto clicável |
| `imoveis[].pendencias` | Diagnósticos e formulários do assistente |
| `valor_observado` | `null` = coluna ausente no arquivo; `""` = vazio |
| `importacao` | Linha do cabeçalho escuro e informação da importação |
