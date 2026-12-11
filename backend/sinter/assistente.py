"""Assistente de revisao do pre-validador: explica pendencias e responde perguntas juridicas.

O codigo detecta e revalida; o modelo (Ollama local) so explica. As
fontes do prompt sao:

* ``[F#]``: trecho oficial da regra (JSON versionado);
* ``[E#]``: evidencia do arquivo de referencia ligado ao imovel no Neo4j;
* ``[L#]``: lote e vizinhos, pelo indice espacial dos lotes;
* ``[D#]``: trechos dos documentos ingeridos (banco de vetores do RAG).

Um valor so e sugerido quando a evidencia o contem e quando o proprio
validador confirma que ele resolve a pendencia. Sem evidencia, a resposta
indica o dado que precisa ser confirmado.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field

from backend.chatbot.agente import Busca, ModeloChat
from backend.chatbot.config import ConfigChat
from backend.chatbot.idioma import parece_portugues
from backend.chatbot.ollama import ErroChat
from backend.sinter.modelos import ImovelArmazenado
from backend.sinter.regras import Pendencia
from backend.sinter.servico import Avaliacao, ErroSinter, NaoEncontrado, ServicoSinter

log = logging.getLogger(__name__)

RECUSA = (
    "Só posso responder perguntas jurídicas e normativas sobre este imóvel e as regras do Sinter."
)
"""Resposta fixa para perguntas fora da area juridica."""

SISTEMA_EXPLICAR = (
    "Você é o assistente de revisão cadastral do Pré-validador Sinter, usado por servidores "
    "municipais. Responda sempre em português do Brasil, em no máximo 4 frases curtas.\n"
    "1. Explique o que o campo significa, o que a regra exige e o que o servidor deve conferir.\n"
    "2. Use somente as informações fornecidas. Não invente leis, artigos, valores nem números.\n"
    "3. Cite a fonte entre colchetes, por exemplo [F1].\n"
    "4. Só mencione um valor se ele estiver na evidência [E1]. Sem evidência, diga qual dado "
    "precisa ser confirmado."
)

SISTEMA_PERGUNTA = (
    "Você é o assistente jurídico do Pré-validador Sinter. Responda sempre em português do "
    "Brasil, em no máximo 5 frases.\n"
    "1. O assunto é jurídico e normativo: legislação, regras do Sinter e do Cadastro "
    "Imobiliário Brasileiro (CIB), registro de imóveis, matrícula, titularidade e obrigações "
    "cadastrais do município.\n"
    "2. Use somente os dados do imóvel e as fontes fornecidas, e cite a fonte entre colchetes, "
    "por exemplo [F1] ou [D1]. Se a resposta não estiver nas fontes, diga que não encontrou "
    "essa informação nos documentos.\n"
    "3. Não invente leis, órgãos, sistemas, artigos, valores nem números."
)

MAX_PERGUNTA = 1000
MAX_TOKENS_PERGUNTA = 350
_TERMOS_JURIDICOS = re.compile(
    r"\b(?:"
    r"imov|cib\b|sinter|cadastr|inscri|matricul|registr|cartor|escritur|tabeli|lei\b|leis\b|"
    r"legisla|legal|decret|norma|instrucao normativa|portaria|jurid|direit|dever|obriga|"
    r"titular|propriet|dono|posse|usucapi|averba|itbi|iptu|tribut|fiscal|imposto|venal|"
    r"lote|terreno|predial|territorial|edifica|constru|area|metrag|cep\b|logradour|endereco|"
    r"bairro|geolot|pendenc|regra|campo|tipo arquitet|receita federal|municip|prefeitura|"
    r"laje|condomin|fracao ideal|desmembr|remembr|regulariza|reurb|multa|prazo|"
    r"corrig|correc|valid|exig|permit|proib"
    r")"
)
"""Vocabulario minimo de uma pergunta juridica ou cadastral (sem acentos, minusculo)."""
N_TRECHOS_DOCUMENTOS = 3
MAX_CHARS_TRECHO = 700
RAIO_VIZINHOS_M = 200.0


@dataclass(frozen=True)
class ItemContexto:
    """Fonte que entrou no prompt.

    Attributes
    ----------
    rotulo : str
        Marcador citado pelo modelo (``F1``, ``E1``, ``L1``, ``D1``).
    tipo : str
        ``regra``, ``evidencia``, ``localizacao`` ou ``documento``.
    fonte : str
        Titulo do documento ou nome do arquivo.
    texto : str
        Conteudo usado.
    url : str
        Endereco publico, quando houver.
    """

    rotulo: str
    tipo: str
    fonte: str
    texto: str
    url: str = ""

    def para_dict(self) -> dict[str, str]:
        """Serializa para a API (``source``/``text`` como no chat do RAG).

        Returns
        -------
        dict of str to str
            ``rotulo``, ``tipo``, ``source``, ``text`` e ``url``.
        """
        return {
            "rotulo": self.rotulo,
            "tipo": self.tipo,
            "source": self.fonte,
            "text": self.texto,
            "url": self.url,
        }


@dataclass
class Explicacao:
    """Resposta de "Como resolver?".

    Attributes
    ----------
    pendencia : dict
        Pendencia explicada.
    explicacao : str
        Texto do modelo (ou texto da regra, se o modelo estiver fora).
    proxima_acao : str
        O que o servidor deve fazer.
    fonte : dict
        Trecho oficial da regra.
    valor_sugerido : str or None
        Valor da evidencia que resolve a pendencia; ``None`` sem evidencia.
    fonte_sugestao : str or None
        Origem do valor sugerido.
    dado_a_confirmar : str or None
        Dado a confirmar quando nao ha sugestao.
    contexto : list of ItemContexto
        Fontes usadas.
    modelo : str or None
        Modelo que gerou o texto; ``None`` quando foi usado o texto da regra.
    avisos : list of str
        Problemas que nao impediram a resposta.
    """

    pendencia: dict[str, object]
    explicacao: str
    proxima_acao: str
    fonte: dict[str, str]
    valor_sugerido: str | None
    fonte_sugestao: str | None
    dado_a_confirmar: str | None
    contexto: list[ItemContexto] = field(default_factory=list)
    modelo: str | None = None
    avisos: list[str] = field(default_factory=list)


@dataclass
class RespostaPergunta:
    """Resposta a uma pergunta livre.

    Attributes
    ----------
    resposta : str
        Texto do modelo.
    contexto : list of ItemContexto
        Fontes usadas.
    modelo : str
        Modelo usado.
    avisos : list of str
        Problemas que nao impediram a resposta.
    """

    resposta: str
    contexto: list[ItemContexto]
    modelo: str
    avisos: list[str] = field(default_factory=list)


class AssistenteSinter:
    """Explica pendencias e responde perguntas juridicas sobre um imovel.

    Parameters
    ----------
    servico : ServicoSinter
        Acesso aos imoveis e as regras.
    chat : ModeloChat or None
        Cliente do Ollama. ``None`` desativa o modelo (explicacoes usam o
        texto da regra e perguntas livres ficam indisponiveis).
    config : ConfigChat or None, optional
        Limites do modelo. ``None`` usa os padroes.
    busca : Busca or None, optional
        Busca no banco de vetores do RAG. ``None`` dispensa os documentos.
    """

    def __init__(
        self,
        servico: ServicoSinter,
        chat: ModeloChat | None,
        config: ConfigChat | None = None,
        busca: Busca | None = None,
    ) -> None:
        self._servico = servico
        self._chat = chat
        self._config = config or ConfigChat()
        self._busca = busca

    def online(self) -> bool:
        """Indica se o modelo de chat responde.

        Returns
        -------
        bool
            ``True`` se o Ollama estiver no ar.
        """
        return self._chat is not None and self._chat.online()

    def explicar(self, importacao_id: str, identificador: str, pendencia_id: str) -> Explicacao:
        """Explica uma pendencia gerada pelo validador.

        Parameters
        ----------
        importacao_id, identificador : str
            Imovel.
        pendencia_id : str
            Id da regra que gerou a pendencia.

        Returns
        -------
        Explicacao
            Explicacao, proxima acao, fonte e, se a evidencia permitir, o
            valor sugerido.

        Raises
        ------
        NaoEncontrado
            Se o imovel nao existir ou nao tiver essa pendencia.
        """
        imovel, avaliacao = self._servico.obter(importacao_id, identificador)
        pendencia = avaliacao.pendencia(pendencia_id)
        if pendencia is None:
            raise NaoEncontrado(f"O imóvel {identificador} não tem a pendência {pendencia_id}")

        avisos: list[str] = []
        contexto = [
            ItemContexto(
                "F1", "regra", pendencia.fonte.titulo, pendencia.fonte.trecho, pendencia.fonte.url
            )
        ]
        sugerido, fonte_sugestao, nota_evidencia = self._sugestao(imovel, pendencia)
        if nota_evidencia:
            contexto.append(
                ItemContexto("E1", "evidencia", fonte_sugestao or "referência", nota_evidencia)
            )
        contexto += self._documentos(
            f"{pendencia.rotulo} {pendencia.campo_sinter} {pendencia.mensagem} Sinter", avisos
        )

        if sugerido is not None:
            proxima = (
                f"Confira o valor {sugerido} em {fonte_sugestao} e confirme a correção de "
                f"{pendencia.rotulo.lower()}."
            )
            confirmar = None
        else:
            proxima = pendencia.acao
            confirmar = f"{pendencia.rotulo} ({pendencia.campo_sinter})"

        atual = valor_legivel(pendencia.valor_observado)
        tarefa = (
            f"O valor atual é {atual}. O valor {sugerido} vem da evidência [E1] "
            f"({fonte_sugestao}), não do manual: diga que o servidor deve conferi-lo nessa fonte."
            if sugerido is not None
            else f"O valor atual é {atual}. Não sugira valor. Diga que é preciso confirmar: "
            f"{confirmar}."
        )
        mensagens = [
            {"role": "system", "content": SISTEMA_EXPLICAR},
            {
                "role": "user",
                "content": f"{_descrever_imovel(imovel, avaliacao)}\n"
                f"{_descrever_pendencia(pendencia)}\n\n"
                f"{_formatar_contexto(contexto)}\n\n"
                f"Tarefa: explique a pendência {pendencia.id}. {tarefa}",
            },
        ]
        texto, modelo = self._gerar(mensagens, avisos)
        if texto is None:
            texto = f"{pendencia.mensagem}. {pendencia.fonte.trecho} {pendencia.acao}"
            avisos.append("Modelo indisponível; explicação montada a partir da regra.")
        return Explicacao(
            pendencia=pendencia.para_dict(),
            explicacao=texto,
            proxima_acao=proxima,
            fonte=pendencia.fonte.para_dict(),
            valor_sugerido=sugerido,
            fonte_sugestao=fonte_sugestao if sugerido is not None else None,
            dado_a_confirmar=confirmar,
            contexto=contexto,
            modelo=modelo,
            avisos=avisos,
        )

    def perguntar(
        self, importacao_id: str, identificador: str | None, pergunta: str
    ) -> RespostaPergunta:
        """Responde uma pergunta livre, restrita a temas juridicos e normativos.

        Parameters
        ----------
        importacao_id : str
            Importacao em revisao.
        identificador : str or None
            Imovel selecionado; ``None`` para perguntas gerais.
        pergunta : str
            Pergunta do servidor.

        Returns
        -------
        RespostaPergunta
            Resposta e fontes.

        Raises
        ------
        ErroSinter
            Pergunta vazia ou longa demais.
        NaoEncontrado
            Importacao ou imovel inexistente.
        ErroChat
            Se o modelo estiver fora do ar.
        """
        pergunta = pergunta.strip()
        if not pergunta or len(pergunta) > MAX_PERGUNTA:
            raise ErroSinter(f"A pergunta deve ter entre 1 e {MAX_PERGUNTA} caracteres")
        if self._chat is None:
            raise ErroChat("Modelo de chat não configurado")
        if self._servico.repositorio.obter_importacao(importacao_id) is None:
            raise NaoEncontrado(f"Importação {importacao_id} não encontrada")
        if not tema_juridico(pergunta):
            # O modelo pequeno nao respeita a restricao so pelo prompt: o filtro fica no codigo.
            aviso = "Pergunta fora do tema jurídico; o modelo não foi consultado."
            return RespostaPergunta(RECUSA, [], self._chat.modelo, [aviso])

        avisos: list[str] = []
        contexto: list[ItemContexto] = []
        dados = "Nenhum imóvel selecionado."
        if identificador:
            imovel, avaliacao = self._servico.obter(importacao_id, identificador)
            dados = _descrever_imovel(imovel, avaliacao)
            atuais = [p for p in avaliacao.pendencias if p.severidade != "aviso"]
            dados += (
                " Pendências atuais: " + "; ".join(f"{p.id} {p.mensagem}" for p in atuais) + "."
                if atuais
                else " O imóvel passou nas regras testadas."
            )
            for n, p in enumerate(avaliacao.pendencias, start=1):
                contexto.append(
                    ItemContexto(
                        f"F{n}",
                        "regra",
                        p.fonte.titulo,
                        f"{p.mensagem}: {p.fonte.trecho}",
                        p.fonte.url,
                    )
                )
            contexto += self._localizacao(importacao_id, imovel, avisos)
        contexto += self._documentos(pergunta, avisos)

        mensagens = [
            {"role": "system", "content": SISTEMA_PERGUNTA},
            {
                "role": "user",
                "content": f"{dados}\n\n{_formatar_contexto(contexto)}\n\nPergunta: {pergunta}",
            },
        ]
        resposta = self._chat.conversar(
            mensagens,
            num_ctx=self._config.num_ctx,
            max_tokens=min(self._config.max_tokens_resposta, MAX_TOKENS_PERGUNTA),
            temperatura=self._config.temperatura,
        )
        texto = resposta.texto
        if _normalizar(texto).startswith(_normalizar(RECUSA)[:30]):
            # O modelo recusou e continuou escrevendo: vale so a recusa.
            texto = RECUSA
        if not parece_portugues(texto):
            avisos.append("O modelo pode não ter respondido em português.")
        return RespostaPergunta(texto, contexto, resposta.modelo, avisos)

    def _sugestao(
        self, imovel: ImovelArmazenado, pendencia: Pendencia
    ) -> tuple[str | None, str | None, str | None]:
        """Procura na evidencia um valor que resolva a pendencia.

        O valor so e sugerido se existir no arquivo de referencia, for
        diferente do atual e passar na mesma regra quando revalidado.

        Parameters
        ----------
        imovel : ImovelArmazenado
            Imovel com a referencia.
        pendencia : Pendencia
            Pendencia a resolver.

        Returns
        -------
        tuple
            ``(valor, fonte, nota)``: valor sugerido (ou ``None``), origem e
            texto da evidencia para o prompt (ou ``None`` sem evidencia).
        """
        ref = imovel.referencia
        if pendencia.categoria != "cadastral" or ref is None:
            return None, None, None
        fonte = f"{ref.fonte}, linha {ref.linha}"
        if pendencia.campo not in ref.campos:
            return None, fonte, f"O arquivo de referência não tem a coluna {pendencia.campo}."
        valor = ref.campos[pendencia.campo].strip()
        nota = f"{pendencia.campo} = {valor or 'vazio'}"
        atual = (imovel.campos.get(pendencia.campo) or "").strip()
        if valor == atual or pendencia.campo not in self._servico.regras.campos_editaveis:
            return None, fonte, nota + " (igual ao valor atual)"
        teste = ImovelArmazenado(
            imovel.identificador,
            imovel.linha,
            imovel.colunas
            if pendencia.campo in imovel.colunas
            else [*imovel.colunas, pendencia.campo],
            {**imovel.campos, pendencia.campo: valor},
            imovel.duplicada,
            imovel.lote,
        )
        if self._servico.avaliar(teste).pendencia(pendencia.id) is not None:
            return None, fonte, nota + " (esse valor também não atende à regra)"
        return valor, fonte, nota

    def _localizacao(
        self, importacao_id: str, imovel: ImovelArmazenado, avisos: list[str]
    ) -> list[ItemContexto]:
        """Descreve o lote e os vizinhos do imovel, pelo indice espacial.

        Parameters
        ----------
        importacao_id : str
            Importacao.
        imovel : ImovelArmazenado
            Imovel de referencia.
        avisos : list of str
            Recebe o aviso se a consulta de vizinhos falhar.

        Returns
        -------
        list of ItemContexto
            ``L1`` (lote) e, se houver, ``L2`` (vizinhos).
        """
        lote = imovel.lote
        if lote is None:
            return [ItemContexto("L1", "localizacao", "Lotes", "Imóvel sem polígono vinculado.")]
        partes = [f"Lote {lote.geolot}"]
        if lote.area_m2:
            partes.append(f"área do polígono {lote.area_m2:.1f} m²")
        if lote.centro:
            partes.append(f"centro lon {lote.centro[0]:.6f}, lat {lote.centro[1]:.6f}")
        itens = [ItemContexto("L1", "localizacao", "Lotes", ", ".join(partes) + ".")]
        try:
            vizinhos = self._servico.repositorio.vizinhos(
                importacao_id, imovel.identificador, RAIO_VIZINHOS_M
            )
        except Exception as erro:  # noqa: BLE001 - vizinhos sao complemento
            log.warning("Consulta de vizinhos falhou: %s", erro)
            avisos.append("Não foi possível consultar os lotes vizinhos.")
            return itens
        if vizinhos:
            texto = "; ".join(
                f"{v['geolot']} a {float(str(v['distancia_m'])):.0f} m" for v in vizinhos
            )
            itens.append(
                ItemContexto(
                    "L2",
                    "localizacao",
                    "Índice espacial dos lotes",
                    f"Lotes a até {RAIO_VIZINHOS_M:.0f} m: {texto}.",
                )
            )
        return itens

    def _documentos(self, consulta: str, avisos: list[str]) -> list[ItemContexto]:
        """Busca trechos nos documentos ingeridos (banco de vetores do RAG).

        Parameters
        ----------
        consulta : str
            Texto da busca.
        avisos : list of str
            Recebe os avisos da busca.

        Returns
        -------
        list of ItemContexto
            Ate ``N_TRECHOS_DOCUMENTOS`` trechos ``D#``; vazio sem busca ou se ela falhar.
        """
        if self._busca is None:
            return []
        try:
            resultado = self._busca.buscar(consulta)
        except Exception as erro:  # noqa: BLE001 - documentos sao complemento
            log.warning("Busca nos documentos falhou: %s", erro)
            avisos.append("A busca nos documentos falhou; resposta sem trechos dos documentos.")
            return []
        avisos.extend(resultado.avisos)
        return [
            ItemContexto(
                f"D{n}",
                "documento",
                f"{c.documento_nome or c.documento_id}, trecho {c.indice + 1}",
                c.texto[:MAX_CHARS_TRECHO],
            )
            for n, c in enumerate(resultado.chunks[:N_TRECHOS_DOCUMENTOS], start=1)
        ]

    def _gerar(
        self, mensagens: list[dict[str, str]], avisos: list[str]
    ) -> tuple[str | None, str | None]:
        """Chama o modelo de chat.

        Parameters
        ----------
        mensagens : list of dict
            Conversa completa.
        avisos : list of str
            Recebe o aviso de idioma.

        Returns
        -------
        tuple
            ``(texto, modelo)``, ou ``(None, None)`` se o modelo estiver fora do ar.
        """
        if self._chat is None:
            return None, None
        try:
            resposta = self._chat.conversar(
                mensagens,
                num_ctx=self._config.num_ctx,
                max_tokens=self._config.max_tokens_resposta,
                temperatura=self._config.temperatura,
            )
        except ErroChat as erro:
            log.warning("Modelo indisponivel: %s", erro)
            return None, None
        if not parece_portugues(resposta.texto):
            avisos.append("O modelo pode não ter respondido em português.")
        return resposta.texto, resposta.modelo


def tema_juridico(pergunta: str) -> bool:
    """Indica se a pergunta e juridica, normativa ou cadastral.

    E um filtro de vocabulario, conservador: perguntas sobre outros
    assuntos (receitas, esportes, programacao...) nao chegam ao modelo.

    Parameters
    ----------
    pergunta : str
        Pergunta do servidor.

    Returns
    -------
    bool
        ``True`` se a pergunta tiver algum termo juridico ou cadastral.
    """
    return bool(_TERMOS_JURIDICOS.search(_normalizar(pergunta)))


def _normalizar(texto: str) -> str:
    """Remove acentos e passa para minusculas.

    Parameters
    ----------
    texto : str
        Texto original.

    Returns
    -------
    str
        Texto sem acentos, em minusculas.
    """
    decomposto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in decomposto if not unicodedata.combining(c)).lower()


def _descrever_imovel(imovel: ImovelArmazenado, avaliacao: Avaliacao) -> str:
    """Resume o imovel para o prompt.

    Parameters
    ----------
    imovel : ImovelArmazenado
        Imovel.
    avaliacao : Avaliacao
        Validacao atual.

    Returns
    -------
    str
        Inscricao, geolot, enquadramento, campos e status.
    """
    enq = avaliacao.enquadramento
    tipo = (
        f"tipo municipal {enq.descricao} ({enq.codigo_municipal}), tipoImovel do Sinter "
        f"{enq.tipo_imovel_sinter} ({enq.natureza})"
        if enq and enq.natureza
        else "tipo municipal sem enquadramento no Sinter"
    )
    campos = ", ".join(f"{c}={imovel.campos.get(c) or 'vazio'}" for c in imovel.colunas)
    return (
        f"Imóvel {imovel.campos.get('inscricao_imobiliaria') or imovel.identificador} "
        f"(geolot {imovel.campos.get('geolot') or 'vazio'}), {tipo}. Campos: {campos}. "
        f"Status: {avaliacao.status}."
    )


def _descrever_pendencia(p: Pendencia) -> str:
    """Resume a pendencia para o prompt.

    Parameters
    ----------
    p : Pendencia
        Pendencia.

    Returns
    -------
    str
        Regra, campo, valor observado e severidade.
    """
    return (
        f"Pendência {p.id}: {p.mensagem}. Campo {p.rotulo} (coluna {p.campo}, campo do Sinter "
        f"{p.campo_sinter}). Valor observado: {valor_legivel(p.valor_observado)}. "
        f"Severidade: {p.severidade}."
    )


def valor_legivel(valor: str | None) -> str:
    """Descreve o valor observado para o prompt.

    Parameters
    ----------
    valor : str or None
        Valor do campo; ``None`` quando a coluna nao existe.

    Returns
    -------
    str
        O valor, ``vazio`` ou ``coluna ausente no arquivo``.
    """
    if valor is None:
        return "coluna ausente no arquivo"
    return valor or "vazio"


def _formatar_contexto(itens: list[ItemContexto]) -> str:
    """Monta o bloco de fontes numeradas.

    Parameters
    ----------
    itens : list of ItemContexto
        Fontes.

    Returns
    -------
    str
        Uma linha ``[rotulo] fonte: texto`` por item.
    """
    if not itens:
        return "Fontes: nenhuma."
    return "Fontes:\n" + "\n".join(f"[{i.rotulo}] {i.fonte}: {i.texto}" for i in itens)
