# Hackathon-Softplan

## Pré-validador Sinter (piloto local)

Tela de revisão cadastral: importa `imoveis.csv` e `lotes.geojson`, mostra os lotes no mapa,
aponta as pendências e permite confirmar a correção com revalidação. O assistente usa o Ollama
local; sem ele, a revisão manual continua funcionando.

### Rodar

Em dois terminais, na raiz do projeto:

```powershell
uv sync
uv run uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

```powershell
cd frontend
npm install
npm run dev
```

Abra http://localhost:5173 e selecione `imoveis.csv` e `lotes.geojson` (extraídos dos zips em
`testes/dados/`). O `gabarito.csv` é recusado na importação.

Assistente (opcional): instale o Ollama e rode `ollama pull qwen2.5:3b`. Endereço e modelo ficam
em `OLLAMA_URL` e `OLLAMA_MODEL` (veja `.env.example`).

### Testes

```powershell
uv run pytest testes/unit/test_sinter_regras.py testes/unit/test_sinter_importacao.py testes/unit/test_sinter_api.py
```
