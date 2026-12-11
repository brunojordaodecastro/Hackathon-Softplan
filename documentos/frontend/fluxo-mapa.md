# Fluxo da aba Mapa (Pré-validador Sinter)

A aba tem três colunas:

| Esquerda | Centro | Direita |
| --- | --- | --- |
| Importação + lista de imóveis | Painel de números, mapa e rodapé | Assistente de revisão |

A regra que guia o fluxo: **o código detecta e revalida as pendências; o modelo só explica; o servidor confirma.** Nenhum valor é alterado sem o clique em "Confirmar e revalidar", e a fonte da correção é obrigatória.

## 1. Abrir a aba

1. `SinterView` lê `sinter-importacao` do `localStorage`.
   - Se existir, carrega `GET /api/importacoes/{id}/imoveis`.
   - Se a importação não existir mais (404 "não encontrada"), limpa a chave e mostra o estado vazio.
2. Verifica o assistente com `GET /api/assistente/status` e pega o nome do modelo em `GET /api/models`. O status é verificado de novo a cada 30 segundos enquanto a aba está aberta.
3. O mapa chama `invalidateSize()` e enquadra a extensão da base, uma vez por importação.

## 2. Importar

```mermaid
sequenceDiagram
    actor U as Servidor
    participant I as ImportacaoPanel
    participant S as SinterView
    participant A as API
    U->>I: seleciona ou arrasta arquivos
    I->>I: classifica: cadastro (CSV), lotes (GeoJSON), referência (CSV "original"), ignora gabarito
    alt tem cadastro e lotes
        I->>A: POST /api/importacoes (XHR com progresso)
        A->>A: lê CSV como texto, cruza por geolot, valida regras e geometria, grava no Neo4j
        A-->>I: {id, imoveis, lotes, status, avisos}
        I->>S: onImportado(r)
        S->>S: salva o id no localStorage
        S->>A: GET /api/importacoes/{id}/imoveis
        A-->>S: {importacao, contadores, extensao, imoveis, mapa}
    else falta arquivo
        I->>U: "Falta o CSV do cadastro" ou "Falta o GeoJSON dos lotes"
    end
```

- A referência (CSV original) só entra se for escolhida **junto** com os outros arquivos. Sem ela, o assistente não sugere valores.
- Os avisos de leitura aparecem num bloco recolhível, por exemplo geolot repetido ou lote sem imóvel.

## 3. Ver o resultado

- **Painel de números:**
  - % prontos (`status_passou` / total);
  - em revisão de mapa (`status_alerta`);
  - impedem o CIB (`status_pendente`).
- **Mapa:** cada lote tem a cor do pior status entre as unidades dele.
  - Azul: pronto.
  - Laranja: revisão de mapa.
  - Vermelho, com o marcador "!": impede o CIB.
  - Cinza tracejado: lote sem imóvel.
- **Lista:** abre em "Com pendência" e mostra o resumo da primeira pendência de cada imóvel.
- **Rodapé:** imóveis, pendências cadastrais, alertas de mapa e avisos.

## 4. Selecionar um imóvel

| Origem | Efeito |
| --- | --- |
| Clique na lista | Seleciona o imóvel e o mapa voa até o lote (`flyToBounds`). |
| Clique no lote ou no "!" | Seleciona uma unidade do lote: a já selecionada, a primeira com problema ou a primeira. |
| Chip no cartão do assistente | Troca entre as inscrições do mesmo lote. |

O lote selecionado ganha contorno escuro e um tooltip fixo. Se o imóvel não tiver polígono, o mapa fica onde está e mostra "lote sem geometria".

## 5. Entender a pendência

```mermaid
sequenceDiagram
    participant R as AssistenteRevisao
    participant A as API
    participant O as Ollama
    R->>R: mostra na hora o diagnóstico (regra, campo, valor atual, ação, fonte)
    loop cada pendência de erro ou alerta, uma vez por imóvel e valor
        R->>A: POST /api/assistente/explicar {importacao_id, inscricao, pendencia_id}
        A->>O: prompt com trecho oficial [F], evidência [E] e documentos [D]
        O-->>A: explicação
        A-->>R: {explicacao, proxima_acao, fonte, valor_sugerido, fonte_sugestao, dado_a_confirmar}
        R->>R: se houver valor sugerido, preenche o formulário (se ainda vazio)
    end
```

- O diagnóstico não espera o modelo, porque vem da validação.
- As explicações são pedidas sozinhas quando o imóvel é selecionado. Avisos só são explicados no botão "Como resolver?".
- **Cada imóvel tem a sua conversa**, pela chave `importação|identificador`. Assim, uma resposta atrasada não aparece em outro imóvel.
- Se o Ollama falhar, a mensagem oferece "Tentar de novo", e a revisão continua com o diagnóstico.

## 6. Corrigir e revalidar

```mermaid
sequenceDiagram
    actor U as Servidor
    participant R as AssistenteRevisao
    participant A as API
    participant S as SinterView
    U->>R: informa valor e fonte (ou só a fonte, se for "retirar o valor")
    U->>R: Confirmar e revalidar
    R->>A: PATCH /api/importacoes/{id}/imoveis/{inscricao} {campo, valor, fonte}
    A->>A: revalida, grava :Correcao (anterior, novo, fonte, status antes/depois)
    A-->>R: {imovel, correcao, resolvidas, novas}
    R->>R: mensagem "Revalidação" na conversa
    R->>S: onCorrigido()
    S->>A: GET /api/importacoes/{id}/imoveis
    S->>S: lista, mapa, números e histórico atualizados
```

| Tipo de correção | Quando | O que é enviado |
| --- | --- | --- |
| Valor | Campo ausente ou inválido (área, CEP, bairro, tipo arquitetônico...) | `valor` digitado + `fonte` |
| Remover | Campo que deve ficar vazio no territorial (`TERR-002`, `TERR-003`, `TERR-004`) | `valor = ""` + `fonte` |

- Inscrição e geolot não são editáveis, porque são as chaves do imóvel e do lote.
- Se outro servidor alterou o mesmo campo nesse meio-tempo, a API responde 409 e o formulário mostra o erro.

## 7. Perguntar

- O campo no rodapé do assistente envia `POST /api/assistente/perguntar`, com o imóvel selecionado.
- O backend recusa perguntas fora do tema jurídico e normativo antes de chamar o modelo.
- A resposta mostra as fontes usadas: regras, localização e documentos.
