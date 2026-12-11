# Fluxo da busca

A busca encontra, entre todos os trechos do Neo4j, os mais úteis para responder a pergunta. Ela funciona como um funil: cada etapa é mais precisa e mais lenta que a anterior, então recebe menos trechos.

## Passo a passo

1. **Banco vazio para a busca.** Se não há nenhum trecho, a busca devolve um aviso e não chama nenhum modelo.
2. **Verificação dos modelos.** Antes de começar, a busca consulta a saúde do embedding e dos rerankers. No modo demo, o reranker 8B nem é consultado.
3. **Busca vetorial.** A pergunta recebe uma instrução em inglês, como o Qwen3-Embedding recomenda, e vira um vetor. O Neo4j devolve os 100 trechos mais próximos por similaridade de cosseno.
4. **Busca textual (BM25).** A pergunta tem os caracteres especiais do Lucene escapados e vai ao índice full-text com analisador para português do Brasil. Esse analisador ignora acentos e reduz palavras ao radical. O Neo4j devolve os 100 trechos com maior pontuação BM25.
5. **Fusão (RRF).** As duas listas são combinadas pela posição de cada trecho, não pela nota, porque cosseno e BM25 têm escalas diferentes. Um trecho que aparece nas duas listas sobe. Ficam até 100 candidatos.
6. **Reranker rápido (0.6B).** Ele lê a pergunta junto com cada candidato e dá uma nota de relevância entre 0 e 1.
   - No modo demo, ele já entrega os 10 melhores.
   - No modo completo, ele mantém 20.
7. **Reranker denso (8B), só no modo completo.** Ele reavalia os 20 e entrega os 10 melhores.
8. **Saída para o agente.** Cada trecho chega com posição, texto, documento de origem e a nota de todas as etapas, mais os avisos e o tempo de cada etapa.

## Quando um modelo está fora do ar

| Situação | O que acontece |
| --- | --- |
| Embedding fora | Só BM25. |
| Reranker 0.6B fora | Vale a ordem da fusão. No modo completo, o 8B recebe os 20 primeiros da fusão. |
| Reranker 8B fora | Vale a ordem do 0.6B. |
| Os dois rerankers fora | Vale a ordem da fusão. |
| Neo4j fora | A busca falha. O chat responde sem trechos e avisa. |

O resultado diz se a busca foi "completa", ou seja, se todas as etapas configuradas rodaram sem aviso.

## Por que o modo demo

A máquina só tem CPU. Medido com textos de 1.500 tokens, o 0.6B leva cerca de 2,2 segundos por trecho e o 8B cerca de 19 segundos. Com 100 trechos no 0.6B e 20 no 8B, cada pergunta levaria em torno de 7 minutos. No modo demo, só o 0.6B roda, e a resposta fica viável para uma apresentação.
