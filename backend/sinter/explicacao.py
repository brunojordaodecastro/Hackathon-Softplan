"""Explicação da pendência por LLM, com a resposta validada em código.

A LLM só explica: a decisão de passar ou não é da regra. Toda resposta passa por
`validar_explicacao`; se falhar (ou a LLM estiver fora do ar), `explicar_seguro` devolve o texto
fixo do regras_sinter_v1_12.json. Este módulo não depende de rede para validar (httpx só é
importado na chamada), então os testes rodam sem servidor de modelo.

Configuração da chamada (variáveis de ambiente):
  LLM_API       "openai" (padrão; llama.cpp /v1/chat/completions) ou "ollama" (/api/chat)
  LLM_BASE_URL  padrão: CHAT_URL do .env; com LLM_API=ollama, OLLAMA_URL ou http://localhost:11434
  LLM_MODEL     padrão: CHAT_MODEL do .env; com LLM_API=ollama, OLLAMA_MODEL ou qwen2.5:7b-instruct
"""
import json
import os
import re

SISTEMA = """Você explica pendências de cadastro imobiliário antes do envio ao Sinter (Receita Federal).
Recebe UMA pendência já detectada por regra. Não decida se o registro está certo ou errado: isso já foi decidido.
Responda em JSON com:
- "para_servidor": 1 a 2 frases técnicas, citando o campo e a regra.
- "para_cidadao": 1 a 2 frases simples, sem jargão, dizendo o que ele precisa informar ou enviar. Se quem_corrige for só "servidor", escreva "".
- "documento_sugerido": documento que comprovaria a correção (ex.: matrícula, habite-se, planta), ou "".
Nunca estime nem sugira valores numéricos (áreas, anos, CEP): peça o dado e o documento que o comprova.
Use SOMENTE o "trecho_oficial" e os dados da entrada. Se algo não estiver ali, não afirme.
Não invente valores, números de lei ou prazos que não estejam na entrada."""

CHAVES = ("para_servidor", "para_cidadao", "documento_sugerido")
LIMITES = {"para_servidor": 400, "para_cidadao": 400, "documento_sugerido": 120}

_NUMERO = re.compile(r"\d+(?:[.,]\d+)*")
_JURIDICO = re.compile(
    r"(?<!\w)(?:lei complementar|lei|decreto|portaria|instru[çc][ãa]o normativa|resolu[çc][ãa]o|artigo|"
    r"prazo|multa|penalidade|san[çc][ãa]o|art\.)(?!\w)", re.I)
_VEREDITO = re.compile(
    r"est[áa] (?:tudo )?(?:correto|certo|ok|v[áa]lido|regular)|pode(?:m)? (?:ser )?ignora\w*|"
    r"n[ãa]o (?:precisa|[ée] necess[áa]rio|h[áa] necessidade de) (?:corrigir|ajustar|alterar)|"
    r"n[ãa]o h[áa] (?:erro|problema|pend[êe]ncia)|sem (?:erro|problema|pend[êe]ncia)", re.I)
_VALOR_SUGERIDO = re.compile(
    r"(?:deve(?:ria)?|precisa|tem que) ser (?:de |igual a )?\d[\d.,]*\s*(?:m²|m2|metros)|"
    r"(?:altere|corrija|mude|troque|ajuste|substitua)\w* para (?:o valor )?(?:de )?\d", re.I)


def _f(s):
    return round(float(s), 6)


def _candidatos(tok):
    """Valores que o token numérico pode representar ('6.404' é 6,404 ou 6404; '3960.0' é 3960)."""
    if "," in tok and "." in tok:
        dec = "," if tok.rfind(",") > tok.rfind(".") else "."
        mil = "." if dec == "," else ","
        return {_f(tok.replace(mil, "").replace(dec, "."))}
    sep = "," if "," in tok else "." if "." in tok else None
    if sep is None:
        return {_f(tok)}
    cands = {_f(tok.replace(sep, "."))} if tok.count(sep) == 1 else set()
    if re.fullmatch(r"\d{1,3}(?:" + re.escape(sep) + r"\d{3})+", tok):
        cands.add(_f(tok.replace(sep, "")))
    return cands or {_f(tok.replace(sep, ""))}


def _numeros(texto):
    return [_candidatos(t) for t in _NUMERO.findall(texto)]


def _texto_permitido(entrada):
    """Texto de onde a explicação pode tirar números. Na regra geográfica (G), só o que a própria
    pendência mostra (problema e valor); nas demais, também o trecho oficial, a explicação fixa
    e o contexto do imóvel."""
    p = entrada.get("pendencia") or {}
    partes = [str(entrada.get("inscricao") or ""), str(p.get("problema") or ""),
              "" if p.get("valor") is None else str(p["valor"])]
    if not str(p.get("regra", "")).startswith("G"):
        partes += [str(v) for v in (p.get("explicacao") or {}).values()]
        partes.append(str((entrada.get("trecho_oficial") or {}).get("texto") or ""))
        partes += [str(v) for v in (entrada.get("contexto_do_imovel") or {}).values()]
    return " ".join(partes)


def _texto_completo(entrada):
    extras = " ".join(str(t.get("texto") or "") for t in entrada.get("trechos_documentos") or [])
    return _texto_permitido(entrada) + " " + str((entrada.get("trecho_oficial") or {}).get("texto") or "") + " " + extras


def validar_explicacao(resposta, entrada):
    """Confere a resposta da LLM. Devolve (ok, motivos, explicacao_limpa).

    Rejeita: estrutura errada; texto longo demais; número que não está na entrada; lei, decreto,
    prazo etc. que não aparece nos textos recebidos; veredito (a IA não decide); valor sugerido
    para preencher. `explicacao_limpa` só vem preenchida quando ok.
    """
    if not isinstance(resposta, dict):
        return False, ["a resposta não é um objeto JSON"], None
    pend = entrada.get("pendencia") or {}
    motivos, limpa = [], {}
    for k in CHAVES:
        v = resposta.get(k)
        if not isinstance(v, str):
            motivos.append(f"campo '{k}' ausente ou não é texto")
            continue
        v = v.strip()
        if len(v) > LIMITES[k]:
            motivos.append(f"'{k}' passa de {LIMITES[k]} caracteres ({len(v)})")
        limpa[k] = v
    if motivos:
        return False, motivos, None
    if pend.get("quem_corrige") == "servidor":
        limpa["para_cidadao"] = ""  # o cidadão não recebe pedido de algo que só o servidor corrige
    elif not limpa["para_cidadao"]:
        motivos.append("'para_cidadao' vazio, mas o cidadão participa da correção")
    if not limpa["para_servidor"]:
        motivos.append("'para_servidor' vazio")

    texto = " ".join(limpa.values())
    permitidos = _numeros(_texto_permitido(entrada))
    for tok, cands in zip(_NUMERO.findall(texto), _numeros(texto)):
        if not any(cands & p for p in permitidos):
            motivos.append(f"número '{tok}' não está na entrada")
    completo = _texto_completo(entrada)
    for m in _JURIDICO.finditer(texto):
        t = m.group(0)
        if not re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", completo, re.I):
            motivos.append(f"citou '{t}', que não aparece nos textos recebidos")
    if _VEREDITO.search(texto):
        motivos.append("a resposta dá um veredito sobre o registro (a decisão é da regra)")
    if _VALOR_SUGERIDO.search(texto):
        motivos.append("a resposta sugere um valor para preencher")
    return (not motivos), motivos, (None if motivos else limpa)


def explicacao_fixa(entrada):
    """Texto do regras_sinter_v1_12.json para a pendência (sempre disponível, sem LLM)."""
    ex = (entrada.get("pendencia") or {}).get("explicacao") or {}
    return {k: str(ex.get(k) or "") for k in CHAVES}


def _carregar_json(texto):
    t = texto.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    return json.loads(t)


def chamar_llm(entrada, timeout=120):
    """Pede a explicação ao servidor configurado e devolve o JSON da resposta (sem validar)."""
    import httpx
    api = os.getenv("LLM_API", "openai").lower()
    mensagens = [{"role": "system", "content": SISTEMA},
                 {"role": "user", "content": json.dumps(entrada, ensure_ascii=False)}]
    if api == "ollama":
        base = os.getenv("LLM_BASE_URL") or os.getenv("OLLAMA_URL") or "http://localhost:11434"
        modelo = os.getenv("LLM_MODEL") or os.getenv("OLLAMA_MODEL") or "qwen2.5:7b-instruct"
        r = httpx.post(f"{base}/api/chat", timeout=timeout, json={
            "model": modelo, "stream": False, "format": "json",
            "options": {"temperature": 0}, "messages": mensagens})
        r.raise_for_status()
        return _carregar_json(r.json()["message"]["content"])
    base = os.getenv("LLM_BASE_URL") or os.getenv("CHAT_URL") or "http://127.0.0.1:8080"
    modelo = os.getenv("LLM_MODEL") or os.getenv("CHAT_MODEL") or "default"
    r = httpx.post(f"{base}/v1/chat/completions", timeout=timeout, json={
        "model": modelo, "temperature": 0, "response_format": {"type": "json_object"},
        "messages": mensagens})
    r.raise_for_status()
    return _carregar_json(r.json()["choices"][0]["message"]["content"])


def explicar_seguro(entrada, chamar=None):
    """Explicação pronta para a tela. `origem` é "llm" (passou na validação) ou "regra" (texto fixo).

    Nunca levanta erro por falha da LLM: indisponível ou resposta rejeitada cai no texto fixo, e
    `motivos_rejeicao` diz o porquê. `chamar` permite trocar o cliente (testes).
    """
    try:
        bruta = (chamar or chamar_llm)(entrada)
    except Exception as e:  # rede, timeout, JSON quebrado: o fallback cobre tudo
        return {**explicacao_fixa(entrada), "origem": "regra",
                "motivos_rejeicao": [f"LLM indisponível ou resposta ilegível: {type(e).__name__}: {e}"]}
    ok, motivos, limpa = validar_explicacao(bruta, entrada)
    if ok:
        return {**limpa, "origem": "llm", "motivos_rejeicao": []}
    return {**explicacao_fixa(entrada), "origem": "regra", "motivos_rejeicao": motivos}
