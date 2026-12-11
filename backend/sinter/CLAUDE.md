# Contexto: pré-validador Sinter/CIB (Hackathon Futures Softplan, 11/12/2026)

## Produto
- **Quem usa:** o servidor do cadastro imobiliário da prefeitura. **Quem paga:** a prefeitura. **Demo:** São Bento do Sul/SC (IBGE 4215802; prazo do interior: 01/01/2027).
- A prefeitura sobe a base de imóveis (NDJSON no formato do Sinter, ou CSV + de-para). A aplicação valida antes do envio e mostra: % pronto, pendências com o código de falha previsto, quem corrige (servidor ou cidadão), mapa dos lotes e explicação da IA. Exporta o NDJSON só com os prontos.
- O cidadão não usa a ferramenta: recebe pelo protocolo (1Doc) um pedido em linguagem simples, responde com o campo e um anexo, e a resposta é pré-validada com as mesmas regras.
- Não integra com o sistema de IPTU nem com o Sinter: só lê arquivos. A transmissão na demo é simulada.

## Regras de projeto
- A validação é código + `regras_sinter_v1_12.json` (versionado). **A IA só explica, nunca decide.**
- A IA recebe a pendência e o trecho do manual (`rag_campos.json` + `rag_chunks.jsonl`). Usar só o trecho, sem inventar lei ou prazo.
- **Nenhum dado pessoal:** descartar os blocos Titular/ITBI na leitura; não guardar a base depois de processar.
- Hackathon: dado real de fonte oficial em caso concreto, fonte + data do recorte + limitação, transparência sobre o uso de IA. Qualquer ferramenta e modelo são permitidos.

## Sinter (Manual Operacional v1.12, 11/12/2025 + documentação web atual)
- Campos para atribuição de CIB: inscricaoImobiliaria, tipoImovel, tpArquitetonico, destinacaoImovel, areaTerreno, areaConstruida, bice, tipoLogradouro, nomeLogradouro, temBairro, bairro, cep.
- Falhas: 0011 (tipo 1 com tpArquitetonico/areaConstruida), 0012 (tipo 2 sem eles), 0013 (tipo 3 sem BICE), 0014 (temBairro sem bairro), 0001 a 0005 (obrigatório, formato, tamanho, domínio, valor).
- DadosGeo (doc web): `idLotePonto` e `idLotePoligono`. Numa alteração, omitir o bloco apaga os vínculos.
- Até 200 UIs por chamada em lote. O envio por arquivo é um ZIP com NDJSON. Autenticação: OAuth client_credentials (não é e-CNPJ). Não existe XML.
- Regra geográfica oficial: lote fora do limite municipal impede o CIB.
- tipoLogradouro: 311 códigos (01–311), validado por faixa. Ex.: 26 Avenida, 117 Estrada, 247 Rodovia, 250 Rua.
- anoConstrutivo: a doc web atual NÃO exige para predial; só gera falha se vier preenchido em terreno (tipo 1). O PDF v1.12 dizia o contrário; a base real pegou o erro (20 falsos positivos).

## Repositório do time (github.com/brunojordaodecastro/Hackathon-Softplan)
- Frontend React + Vite + react-leaflet (abas Documentos, Chat, Mapa). O `api.js` espera `/api/documents`, `/api/chat`, `/api/models`, `/api/locations`.
- Backend (main em bedbe6e): RAG com Neo4j (vetor + BM25 + RRF) e rerank; chatbot no Ollama (OLMoE-1B-7B, `OLLAMA_URL`/`CHAT_MODEL`). `backend/api/app.py` (FastAPI) tem `/api/health`, `/api/models`, `/api/chat` e `/api/documents`. **Não tem rota do validador nem `/api/locations`.** A main exige docstrings NumPy (`testes/unit/test_docstrings.py`) e `ruff check`/`ruff format` limpos.

## Branch `soft001` (pendências completas em backend/sinter/README.md)
1. **Feito:** `backend/sinter/` (validar.py, explicacao.py, regras, rag/), `dados_demo/`, `testes/unit/test_sinter.py` (pytest, sem rede) e `testes/sinter/` (baterias). `validar_arquivo(conteudo, areas_lotes)` devolve os dados sem estado; `explicar_seguro(entrada)` valida a resposta da LLM e cai no texto fixo.
2. **A fazer (API, com o time da main):** rotas `POST /api/validacao`, `GET /api/validacao/resumo`, `POST /api/explicar`, rota do mapa (polígonos por status; o `/api/locations` do api.js é de pontos) e `GET /api/exportar`. Upload CSV + de-para não existe.
3. **A fazer:** `frontend/src/Validacao.jsx` (nova aba): upload, painel, lista de pendências com o código de falha, mapa de lotes em polígonos coloridos por status (preferCanvas), explicação da IA, exportar, tela simulada do protocolo do cidadão.
4. Antes de mexer no validador: `python -m pytest testes/unit/test_sinter.py` (roda também as baterias de testes/sinter/).
5. Visual Softplan: fonte Sora; #5C5CFF (primária), #181A29 (escuro), #44486B (texto), #F1F2F7 (fundo), #D9D9FC (lavanda); cards com `border-radius: 40px 0`; botões com 4px.
6. Plano B: se o Neo4j e os modelos não subirem, a explicação usa o texto fixo do JSON de regras e a busca por palavra no rag_chunks.jsonl.

## Base piloto real (dados_demo/sao_bento/)
- 40 imóveis reais de São Bento do Sul, extraídos em 11/12/2026 do MapServer da prefeitura (geo.saobentodosul.sc.gov.br, Cadastro_Imobiliario), sem titulares. Arquivos: inclusoes.ndjson (formato de envio por arquivo), imoveis.csv, lotes.geojson (WGS84). Amostra intencional: terrenos sem área construída e casas residenciais.
- `python backend/sinter/validar.py --arquivo dados_demo/sao_bento/inclusoes.ndjson --lotes dados_demo/sao_bento/lotes.geojson` → 40/40 podem ser enviados; 3 alertas de área cadastro × mapa: 01.17.0021.0470 (168%), 01.06.0003.1285 (71%), 01.17.0070.0225 (38%). Esses são os casos da demo no mapa.
- testes/sinter/testes_falhas.py 20000: fuzz com falhas combinadas; tem que dar tudo certo.
- Cada pendência traz "explicacao" fixa do JSON; a LLM só adapta o texto no "Como resolver?".
- testes/sinter/testes_ficticios.py: 40 casos de borda inventados; rodar antes de mexer no validar.py (tem que dar 40/40).
- dados_demo/sao_bento_falhas/: mesma base com 6 falhas inseridas + gabarito.csv. `python testes/sinter/comparar_gabarito.py dados_demo/sao_bento_falhas` → 6/6.
- Os 10 casos simulados (dados_demo/imoveis_exemplo.ndjson) mostram as falhas do Sinter (0011–0014); declarar que são simulados.

## Fatos para o pitch (com fonte)
- TCE-SC (05/10/2026): 225 de 295 municípios aderiram ao Sinter, 29 com CIB ativo.
- ETP de Tapes/RS (21/09/2026): R$ 8.640 por um serviço avulso com o mesmo escopo; a prefeitura escolheu o fornecedor do IPTU (GOVBR AR) por dependência técnica. O concorrente real é o fornecedor do IPTU; a mitigação é ler só o arquivo de saída.
- O exemplo do próprio manual usa tpArquitetonico=12, que está fora da tabela. A doc web mudou em 2026 sem versão.
- Dispensa de licitação 2026: R$ 65.492,11. O CIGA (consórcio SC) é canal e possível concorrente.
- Não usar: e-CNPJ, XML, "18 destinações", código 0103, "duplicidade irreversível", ROI sem fonte.
