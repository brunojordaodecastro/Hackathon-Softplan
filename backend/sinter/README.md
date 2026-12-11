# Pré-validador Sinter: exemplos para testar regras e LLM

| Arquivo | O que é |
|---|---|
| `dados_demo/imoveis_exemplo.ndjson` | 10 imóveis fictícios no formato do Sinter (1 por linha): 1 certo e 9 com erros comuns. O campo `_caso` descreve o erro e não vai para o Sinter |
| `regras_sinter_v1_12.json` | Domínios e regras tirados do Manual Operacional v1.12, mais as regras do produto (G, P e D) e uma explicação fixa por regra |
| `areas_lotes_mapa.json` | Área do lote "no mapa" por `idParcela`. Exemplo com uma entrada só; na base real a área vem do `lotes.geojson` (`--lotes`). Opcional |
| `validar.py` | `validar_arquivo()` devolve os dados da validação; a linha de comando imprime, grava `prontos_para_envio.ndjson` e, com `--llm`, pede a explicação de cada pendência |
| `explicacao.py` | Chamada à LLM (configurável) e validação da resposta em código, com fallback para o texto fixo do JSON de regras |
| `testes/unit/test_sinter.py` | Testes de `validar_arquivo` e da validação da resposta da LLM (sem rede) |

Rodar da raiz do repositório (os caminhos são relativos ao próprio validar.py):
```bash
python backend/sinter/validar.py                    # só regras, com dados_demo/imoveis_exemplo.ndjson
python backend/sinter/validar.py --mostrar-prompt   # mostra o que a LLM recebe
python backend/sinter/validar.py --llm              # explica cada pendência (resposta validada)
python -m pytest testes/unit/test_sinter.py
```
`--saida` muda onde o NDJSON dos prontos é gravado. Servidor da LLM, por variável de ambiente:
`LLM_API` (`openai`, padrão, para o llama.cpp; ou `ollama`), `LLM_BASE_URL` (padrão `CHAT_URL` do `.env`) e `LLM_MODEL` (padrão `CHAT_MODEL`). Sem servidor, a explicação sai do texto fixo.

## Uso como biblioteca (para a API, o mapa e o chat)
```python
from backend.sinter import validar

areas = validar.carregar_lotes("dados_demo/sao_bento/lotes.geojson")   # lote -> m²; None desliga G01/G03
r = validar.validar_arquivo(conteudo_do_upload, areas)                  # texto ou bytes do NDJSON; sem estado, sem I/O
r["percentual"], r["por_regra"], r["registros_prontos"]                 # painel e exportação
for im in r["imoveis"]:        # im["status"]: pronto | alerta | pendente | invalido  -> cor do lote no mapa
    for p in im["pendencias"]:  # p["id"], regra, campo, problema, quem_corrige, impede_cib, explicacao
        entrada = validar.montar_entrada_llm(im["inscricao"], im["contexto"], p)   # o que a LLM recebe
        texto = validar.explicar_seguro(entrada)                        # {para_servidor, para_cidadao, documento_sugerido, origem, motivos_rejeicao}
```
- `status`: `pronto` (sem pendência), `alerta` (só avisos como G01; pode ir no NDJSON), `pendente` (impede o CIB), `invalido` (linha que não é JSON).
- `origem` é `llm` (resposta passou na validação) ou `regra` (texto fixo). Mostrar na tela que o texto é gerado por IA quando for `llm`.
- `validar_arquivo` não guarda a base: quem chama decide quanto tempo manter o resultado e deve apagá-lo depois.
- `registros_prontos` já sai sem os blocos `Titular`/`ITBI`.

## O que a validação da resposta da LLM rejeita
Estrutura fora de `para_servidor`/`para_cidadao`/`documento_sugerido`, texto longo demais, número que não está na entrada (na regra geográfica G, só os de `problema` e `valor`), lei, decreto, prazo ou multa que não aparece nos textos recebidos, veredito ("está correto", "pode ignorar") e valor sugerido para preencher. Nesses casos, e se a LLM cair, a explicação vem do JSON de regras. Não valida idioma nem qualidade do texto.

## Regras de dados aplicadas
- Os blocos `Titular` e `ITBI` (CPF e nome) existem no payload do Sinter, mas são opcionais. O validador ignora esses blocos, e eles nunca vão para a tela nem para a LLM.
- O payload do Sinter não tem geometria. O vínculo com o mapa é feito por `idParcela` ou `inscricaoImobiliaria`.
- `tipoLogradouro`: validado por faixa, 1 a 311, conforme a tabela da documentação web atual (não o PDF v1.12).

## Base de consulta (RAG)
- `backend/sinter/rag/rag_campos.json`: um trecho por campo do CIB (tipo, tamanho, regra e domínio), transcrito do Manual v1.12. Já é anexado ao prompt da LLM. **Confira com o PDF original antes da apresentação.**
- `backend/sinter/rag/baixar_documentos.py`: baixa na sua máquina os 12 documentos oficiais (manual, FAQ, comunicados, roteiro técnico, CNM, decreto, LC 214, TCE-SC) e gera `rag_chunks.jsonl` na mesma pasta (fora do git). Quando esse arquivo existir, o `validar.py` também anexa trechos dos documentos completos.
  `pip install requests pypdf beautifulsoup4 && python backend/sinter/rag/baixar_documentos.py`
- Ficam de fora: a documentação web do Sinter (montada por JavaScript, salvar à mão) e a IN RFB 2.275/2025 (baixar pelo site de normas da Receita).

## Base real de São Bento do Sul
```
python backend/sinter/validar.py --arquivo dados_demo/sao_bento/inclusoes.ndjson --lotes dados_demo/sao_bento/lotes.geojson
```
40 imóveis reais (prefeitura, extraídos em 11/12/2026, sem titulares). Resultado esperado: 40/40 podem ser enviados e 3 alertas de área (cadastro × mapa).

## Teste com gabarito (base com falhas inseridas)
```
python backend/sinter/comparar_gabarito.py dados_demo/sao_bento_falhas
```
6 falhas inseridas (CEP ausente, CEP com formato errado, bairro ausente, área construída em terreno, predial sem área construída, lote sem polígono). Resultado: 6/6, mais 3 alertas de área que já existem na base original.

## Testes com dados fictícios
```
python backend/sinter/testes_ficticios.py
```
40 casos de borda inventados (texto vindo de planilha, NaN do pandas, CEP com hífen, bairro longo, área zero, lote fora do mapa, bloco Titular...). Tem que dar 40/40 antes de qualquer commit no validador.

## Testes de falhas combinadas (fuzz)
```
python backend/sinter/testes_falhas.py 20000
```
88 falhas isoladas, 20.000 imóveis com 1 a 5 falhas sorteadas e 9 arquivos ruins (vazio, BOM, CRLF, JSON quebrado, latin-1...). O esperado de cada imóvel é a soma das regras das falhas sorteadas.

Cada pendência já sai com `explicacao` (para_servidor, para_cidadao, documento_sugerido) vinda do JSON de regras. A LLM é opcional.
