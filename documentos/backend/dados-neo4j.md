# Dados no Neo4j

Um único banco guarda três conjuntos independentes. Cada um usa rótulos próprios e nenhum aponta para o outro.

## RAG: documentos e trechos

| Rótulo | O que representa | Propriedades principais |
| --- | --- | --- |
| `Documento` | Um arquivo ingerido. | id (SHA-256 do texto), caminho, nome, número de caracteres, número de trechos, data da ingestão. |
| `Chunk` | Um trecho de 1024 tokens. | id ("documento:posição"), id do documento, posição, texto, número de tokens, vetor de 4096 dimensões. |

| Relacionamento | Ligação |
| --- | --- |
| `TEM_CHUNK` | Do documento para cada trecho dele. |
| `PROXIMO` | De um trecho para o seguinte, na ordem do documento. Permite buscar os vizinhos de um trecho encontrado. |

| Índice | Tipo | Uso |
| --- | --- | --- |
| `chunk_embedding` | Vetorial (HNSW, cosseno, 4096 dimensões) | Busca por significado. |
| `chunk_texto` | Full-text (Lucene, analisador `brazilian`) | Busca por palavras, com ranking BM25. |
| `documento_id`, `chunk_id` | Unicidade | Impedem documento ou trecho duplicado. |
| `documento_caminho` | Comum | Acha a versão anterior quando o mesmo arquivo é reenviado. |

A dimensão do índice vetorial precisa ser igual à do modelo de embedding. Na inicialização, o código confere isso e recusa seguir se forem diferentes. Trocar de modelo exige remover o índice e reingerir os documentos.

## Pré-validador Sinter

| Rótulo | O que representa |
| --- | --- |
| `Importacao` | Um envio de arquivos: data, nomes dos arquivos, versão das regras, município, colunas, avisos e contagens. |
| `Imovel` | Uma unidade do cadastro, com as colunas do CSV como texto e o status. |
| `Lote` | Um polígono do GeoJSON, com geometria, validade, área em m², extensão e centro (ponto espacial). |
| `Referencia` | Uma linha do arquivo de referência usada como evidência. |
| `Correcao` | Uma correção confirmada pelo servidor, com antes, depois, fonte e status. |

| Relacionamento | Ligação |
| --- | --- |
| `TEM_LOTE` | Da importação para cada lote. |
| `CONTEM` | Da importação para cada imóvel. |
| `NO_LOTE` | Do imóvel para o lote dele. |
| `TEM_REFERENCIA` | Do imóvel para a evidência. |
| `TEM_CORRECAO` | Do imóvel para cada correção. |

Os índices do Sinter cobrem os ids da importação e da correção, a chave e a inscrição do imóvel e a chave e o geolot do lote. O centro do lote tem índice espacial, usado para achar lotes vizinhos.

## Memória da prova de conceito

O rótulo `Memory`, com índices vetorial e full-text próprios, vem da primeira prova de conceito. O fluxo atual não o usa.
