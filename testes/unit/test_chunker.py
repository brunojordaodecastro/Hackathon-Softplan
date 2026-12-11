"""Testes unitarios do chunker por tokens."""

import pytest

from backend.ingestao.chunker import dividir_em_chunks


def tokens_por_caractere(texto: str) -> list[int]:
    """Tokenizador falso: cada caractere e um token.

    Parameters
    ----------
    texto : str
        Texto a "tokenizar".

    Returns
    -------
    list of int
        Comprimento em bytes UTF-8 de cada caractere.
    """
    return [len(c.encode("utf-8")) for c in texto]


def test_chunks_tem_tamanho_fixo_e_ultimo_fica_com_o_resto():
    texto = "abcdefghij" * 25  # 250 tokens
    trechos = dividir_em_chunks(texto, tokens_por_caractere(texto), tokens_por_chunk=100)
    assert [t.n_tokens for t in trechos] == [100, 100, 50]
    assert [t.indice for t in trechos] == [0, 1, 2]


def test_concatenacao_reconstroi_o_texto_original():
    texto = "Ingestão de ações e corações.\n" * 40
    trechos = dividir_em_chunks(texto, tokens_por_caractere(texto), tokens_por_chunk=64)
    assert "".join(t.texto for t in trechos) == texto


def test_offsets_em_bytes_sao_contiguos():
    texto = "olá mundo " * 30
    trechos = dividir_em_chunks(texto, tokens_por_caractere(texto), tokens_por_chunk=50)
    assert trechos[0].inicio_byte == 0
    for anterior, atual in zip(trechos, trechos[1:], strict=False):
        assert anterior.fim_byte == atual.inicio_byte
    assert trechos[-1].fim_byte == len(texto.encode("utf-8"))


def test_texto_menor_que_um_chunk_vira_um_unico_chunk():
    trechos = dividir_em_chunks("curto", [1] * 5, tokens_por_chunk=1024)
    assert len(trechos) == 1
    assert trechos[0].texto == "curto"
    assert trechos[0].n_tokens == 5


def test_texto_vazio_nao_gera_chunks():
    assert dividir_em_chunks("", [], tokens_por_chunk=10) == []


def test_corte_nao_quebra_caractere_multibyte():
    # O emoji tem 4 bytes; o tokenizador falso o divide em 4 tokens de 1 byte
    # (como acontece com byte-level BPE). O corte em 3 tokens cairia no meio dele.
    texto = "ab😀cd"
    comprimentos = [1, 1, 1, 1, 1, 1, 1, 1]
    trechos = dividir_em_chunks(texto, comprimentos, tokens_por_chunk=3)
    assert "".join(t.texto for t in trechos) == texto
    assert all(t.n_tokens <= 3 or "😀" in t.texto for t in trechos)
    assert any(t.texto.endswith("😀") or t.texto.startswith("😀") for t in trechos)


def test_caractere_multibyte_maior_que_o_chunk_fica_inteiro():
    texto = "😀"
    trechos = dividir_em_chunks(texto, [1, 1, 1, 1], tokens_por_chunk=2)
    assert [t.texto for t in trechos] == ["😀"]


def test_chunks_so_com_espacos_sao_descartados_e_indices_renumerados():
    texto = "a" * 10 + " " * 10 + "b" * 10
    trechos = dividir_em_chunks(texto, [1] * 30, tokens_por_chunk=10)
    assert [t.texto for t in trechos] == ["a" * 10, "b" * 10]
    assert [t.indice for t in trechos] == [0, 1]


@pytest.mark.parametrize("tamanho", [0, -1])
def test_tamanho_invalido_gera_erro(tamanho):
    with pytest.raises(ValueError, match="tokens_por_chunk"):
        dividir_em_chunks("abc", [1, 1, 1], tokens_por_chunk=tamanho)


def test_soma_dos_tokens_diferente_do_texto_gera_erro():
    with pytest.raises(ValueError, match="somam"):
        dividir_em_chunks("abc", [1, 1], tokens_por_chunk=10)


def test_token_sem_bytes_gera_erro():
    with pytest.raises(ValueError, match="1 byte"):
        dividir_em_chunks("ab", [2, 0], tokens_por_chunk=10)
