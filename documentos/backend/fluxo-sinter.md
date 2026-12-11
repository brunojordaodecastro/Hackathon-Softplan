# Fluxo do pré-validador Sinter (aba Mapa)

O pré-validador confere a base de imóveis da prefeitura antes do envio ao Sinter (Receita Federal) e ajuda o servidor do cadastro a corrigir as pendências. Esta parte foi escrita por outra pessoa do time. O texto abaixo resume o que os módulos descrevem sobre si mesmos.

Ele é separado do RAG. Os dados ficam em rótulos próprios do Neo4j, e os documentos ingeridos só entram como fonte complementar do assistente.

## Importação

1. **O frontend envia três arquivos:** o CSV do cadastro imobiliário, o GeoJSON dos lotes e, se houver, um CSV de referência com evidências para correção.
2. **O cadastro é lido como texto.** Inscrição imobiliária e geolot guardam pontos e zeros à esquerda. Cada linha recebe um identificador: a própria inscrição ou "linha-N", quando a inscrição está vazia ou repetida. A repetição vira pendência.
3. **Os lotes são lidos e conferidos.** O código verifica a geometria de cada polígono e calcula a área em metros, reprojetando de coordenadas geográficas (EPSG:4326) para SIRGAS 2000 / UTM 22S (EPSG:31982).
4. **Cadastro e lotes são cruzados pelo geolot.**
5. **Cada imóvel é validado** pelas regras cadastrais e pelas regras de mapa (detalhes abaixo).
6. **Tudo é gravado no Neo4j:** a importação, os imóveis, os lotes, as referências e as ligações entre eles.

## Validação

- **As regras ficam em JSON versionado,** na pasta `backend/sinter/regras/`. Cada regra tem campo, verificação, severidade e fonte oficial.
- **Enquadramento.** Antes das regras que dependem da natureza do imóvel (territorial ou predial), o tipo municipal é traduzido para o tipo do Sinter por um de-para. Sem enquadramento, essas regras não rodam.
- **Regras de mapa.** Comparam a área do polígono com a área cadastral do terreno. A diferença vira alerta, nunca correção automática.
- **Resultado de cada imóvel:** um status (pendente, alerta ou passou), as pendências com a mensagem e a ação sugerida, e os campos que não puderam ser verificados.

## Correção e revalidação

1. **O servidor escolhe um imóvel e confirma uma correção:** campo, valor novo, fonte e, se quiser, uma observação.
2. **A correção só é gravada se o valor atual ainda for o que o servidor viu.** Se o campo mudou nesse meio-tempo, a correção é recusada por conflito.
3. **O imóvel é revalidado na hora.** A resposta diz quais pendências foram resolvidas e quais surgiram.
4. **Cada correção fica no histórico,** com o valor anterior, o novo, a fonte e o status antes e depois.

## Assistente

O assistente explica pendências e responde perguntas jurídicas e normativas sobre um imóvel. Ele usa o modelo local do Ollama.

- **O código detecta e revalida. O modelo só explica.**
- **O prompt cita só fontes identificadas:**
  - o trecho oficial da regra;
  - a evidência do arquivo de referência ligada ao imóvel;
  - o lote e os vizinhos, encontrados pelo índice espacial;
  - trechos dos documentos ingeridos no RAG.
- **Um valor só é sugerido** quando a evidência o contém e o próprio validador confirma que ele resolve a pendência. Sem evidência, a resposta diz qual dado precisa ser confirmado.
- **Perguntas livres** são aceitas só sobre temas jurídicos, normativos ou cadastrais.
