# Dependências

Esta pasta instala e inicia tudo o que o projeto precisa para rodar localmente: venv, Neo4j, llama.cpp e modelos.

## Uso rápido

Na raiz do projeto, dê duplo clique ou rode no terminal:

```powershell
.\instalar.bat    # instala tudo
.\iniciar.bat     # sobe o Neo4j e o servidor de embeddings
```

Instalar só algumas etapas:

```powershell
.\dependencias\install.ps1 -Only venv,llama   # opções: uv, venv, neo4j, llama, models, frontend
```

O instalador pode ser executado várias vezes. O que já está instalado é pulado.

## Arquivos

| Arquivo | Função |
|---|---|
| `install.ps1` | Instalador. Executa as etapas venv, llama, neo4j e models. |
| `start.ps1` | Sobe o Neo4j (console) e o `llama-server` de embedding na porta 8084. |
| `requirements.txt` | Pacotes Python instalados no `.venv` da raiz. |
| `models.json` | Lista de modelos GGUF baixados do Hugging Face. |
| `llama.cpp/`, `neo4j/`, `models/` | Criadas na instalação. Estão no `.gitignore`. |

## O que cada etapa faz

- **uv:** instala o [uv](https://docs.astral.sh/uv/) via winget, se ele ainda não existir.
- **venv:** roda `uv sync` na raiz, que cria o `.venv` e instala as dependências do `pyproject.toml` (com o grupo dev). Exige Python 3.12 já instalado.
- **frontend:** instala o Node.js LTS via winget, se faltar, e roda `npm install` em `frontend/`.
- **llama:** baixa o zip `llama-*-bin-win-cpu-x64.zip` da release mais recente do llama.cpp que tenha esse arquivo.
- **neo4j:** baixa o Neo4j Community 5.26.0 e define a senha com o valor de `NEO4J_PASSWORD` do `.env`. Instala o Java 21 via winget se ele não for encontrado. A senha só é definida na primeira instalação e precisa ter pelo menos 8 caracteres.
- **models:** baixa cada modelo de `models.json` para `models/`. O modelo atual (Qwen3-Embedding-8B Q4_K_M) tem cerca de 5 GB.

## Variáveis opcionais

| Variável | Padrão | Exemplo |
|---|---|---|
| `LLAMA_VARIANT` | `cpu-x64` | `vulkan-x64`, `cuda-12.4-x64` |
| `NEO4J_VERSION` | `5.26.0` | `5.26.1` |

```powershell
$env:LLAMA_VARIANT = 'vulkan-x64'; .\instalar.bat
```

## Configuração no `.env`

O `.env` precisa ter `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`, `EMBEDDING_URL` e `EMBEDDING_DIM`. O modelo padrão gera vetores de 4096 dimensões, então `EMBEDDING_DIM=4096`. A porta de `EMBEDDING_URL` deve ser a mesma do `start.ps1` (8084).

## Limitações conhecidas

- O `testes/check_servicos.py` também espera os servidores de chat (8080), rerank denso (8082) e rerank rápido (8083). Os modelos deles ainda não estão no `models.json` e o `start.ps1` não os inicia.
- O instalador não instala o Python nem o runtime do Visual C++, que o llama.cpp exige.
- O Java depende do winget, que pode não existir ou pedir permissão de administrador. Se falhar, instale o Java 21 manualmente.
- A versão do llama.cpp é só CPU por padrão. Em máquinas com GPU, use `LLAMA_VARIANT`.
- O `start.ps1` e a instalação completa (Neo4j, llama.cpp, modelo) não foram testados de ponta a ponta.

## Testes

```powershell
.\.venv\Scripts\python.exe -m pytest testes/unit/test_instalacao.py                       # tudo
.\.venv\Scripts\python.exe -m pytest testes/unit/test_instalacao.py -m "not instalacao"   # sem internet
```
