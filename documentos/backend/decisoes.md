# Ideias, decisões e limitações

## Por que cada escolha

| Decisão | Ideia | Troca aceita |
| --- | --- | --- |
| Neo4j para vetores, texto e grafo | Um banco só, sem Docker nem WSL, com índice vetorial, full-text BM25 e relacionamentos. | Menos opções de ajuste fino que um banco vetorial dedicado. |
| Trechos fixos de 1024 tokens | Regra simples e previsível, medida pelo tokenizador do próprio modelo de embedding. | Um trecho pode cortar uma ideia no meio. Não há sobreposição entre trechos. |
| Busca híbrida (vetor + BM25) | O vetor acha sinônimos e paráfrases. O BM25 acha nomes, códigos e números exatos, como "8084". | Duas consultas por pergunta. |
| Fusão por RRF | Junta notas de escalas diferentes sem precisar calibrar. | Ignora o tamanho da diferença entre as notas. |
| Rerank em cascata | O 0.6B filtra rápido e o 8B ordena com precisão só os melhores. | Em CPU, o 8B é lento demais para a demo e fica desligado. |
| Clientes HTTP próprios | Cada resposta dos modelos é conferida: quantidade, ordem, dimensão e índices. | Mais código do que usar uma biblioteca pronta. |
| Português garantido por instrução e conferência | O OLMoE às vezes respondia em espanhol. Refazer uma vez resolve a maioria dos casos. | A detecção é heurística e pode errar em textos muito técnicos. |
| Histórico só em memória | Simples e sem dados pessoais gravados. | O histórico some quando a API reinicia. |
| Ingestão dentro da requisição de envio | O usuário vê o resultado na hora, sem fila nem acompanhamento à parte. | Um PDF grande pode levar minutos (cerca de 9 s por trecho em CPU). |
| Leitor de DOCX com a biblioteca padrão | Nenhuma dependência nova. | Cabeçalhos, rodapés e caixas de texto ficam de fora. |
| CSV como "coluna: valor" por linha | Cada trecho faz sentido sozinho para a busca e para o modelo. | O texto fica mais longo que o CSV original. |
| No Sinter, o código decide e a IA explica | A validação é auditável e repetível. A IA só ajuda a entender e a corrigir. | O assistente não descobre problemas que as regras não cobrem. |

## Limitações conhecidas

- **Contexto do OLMoE.** São 4096 tokens, e cabem cerca de 2 dos 10 trechos recuperados.
- **Velocidade em CPU.** A busca com o 8B levaria minutos por pergunta, por isso a demo usa só o 0.6B.
- **PDF escaneado.** Não há OCR. Um PDF só com imagem é recusado por não ter texto.
- **Limite de documentos.** O limite de 10 conta todos os documentos do banco, inclusive os ingeridos pela linha de comando.
- **Ingestão pela linha de comando.** Ingerir a pasta `documentos/` de forma recursiva também ingere esta documentação, porque são arquivos MD. Pode ser útil, para o chatbot responder sobre o backend, ou indesejado.
- **Rota de locais.** A rota antiga de locais do mapa não existe. A aba Mapa usa as rotas do Sinter.

## Ideias para depois

- Trechos menores ou com sobreposição, para caber mais contexto no OLMoE.
- Trazer os trechos vizinhos (relacionamento `PROXIMO`) do melhor trecho, para dar continuidade à resposta.
- Ingestão em segundo plano, com o status de cada documento na lista.
- Histórico de conversa no Neo4j, aproveitando a ideia da memória da prova de conceito.
- OCR para PDFs escaneados.
- Ligar o reranker 8B só quando houver GPU disponível.
