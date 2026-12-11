# Fluxo de ingestão (aba Documentos)

A ingestão transforma um arquivo em trechos com vetores dentro do Neo4j. Ela roda na mesma requisição do envio, então o botão fica em "Enviando…" até terminar.

## Passo a passo do envio

1. **O frontend envia o arquivo** para a rota de documentos, no campo `file`.
2. **O nome é limpo.** Saem pastas do nome (impede `../`), caracteres estranhos viram `_`, pontos do início somem e nomes reservados do Windows ganham um prefixo. Extensões aceitas: PDF, DOCX, CSV, TXT e MD.
3. **Os limites são conferidos.** O arquivo não pode estar vazio nem passar de 20 MB. Se o nome for novo e já houver 10 documentos, o envio é recusado.
4. **O arquivo vai para a pasta `documentos/`.** Se já existir um arquivo com o mesmo nome, ele é renomeado como reserva antes.
5. **O texto é extraído** conforme o formato (detalhes abaixo). As quebras de linha são padronizadas e o id do documento é o SHA-256 desse texto.
6. **Conteúdo repetido é pulado.** Se o mesmo texto já está no banco, nada é reprocessado.
7. **O texto é tokenizado** pelo próprio servidor de embedding. O servidor devolve o tamanho em bytes de cada token, e o código confere que a soma reconstrói o texto exato.
8. **O texto é cortado** em trechos de 1024 tokens, sem sobreposição. O último trecho fica com o resto. Se um corte cairia no meio de um caractere, ele recua até o início do caractere. Trechos só com espaços são descartados.
9. **Cada trecho recebe um vetor** de 4096 dimensões, pedido em lotes de 4.
10. **Tudo é gravado numa transação só:** o documento, os trechos, os vetores e as ligações. Se o mesmo arquivo (mesmo caminho) já existia, a versão antiga é apagada dentro da mesma transação.
11. **A resposta volta ao frontend:** 201 se o documento é novo, 200 se o conteúdo já existia.

## Quando algo dá errado

| Situação | O que acontece |
| --- | --- |
| Formato não aceito, arquivo vazio, PDF escaneado sem texto, arquivo corrompido | Recusado com 422. O arquivo novo é apagado e a reserva volta. |
| Arquivo maior que 20 MB | Recusado com 413. |
| Já existem 10 documentos e o nome é novo | Recusado com 409. Reenviar um nome existente continua permitido. |
| Embedding, tokenizador ou Neo4j fora do ar | Recusado com 503. A pasta volta ao estado anterior e o banco não muda. |
| Mesmo conteúdo com outro nome | O arquivo novo é descartado e o documento existente é devolvido. |

## Como cada formato vira texto

| Formato | Ideia |
| --- | --- |
| TXT e MD | Lidos como UTF-8, com ou sem BOM. |
| PDF | Texto de cada página, separado por uma linha em branco. PDF só com imagem não tem texto e é recusado. |
| DOCX | Parágrafos e tabelas na ordem do documento. Cada linha de tabela vira as células separadas por barra vertical. Cabeçalho, rodapé e caixas de texto ficam de fora. |
| CSV | Uma linha de texto por registro, no formato "Linha n: coluna: valor; coluna: valor". Assim cada trecho faz sentido sozinho, mesmo sem o cabeçalho por perto. O separador é detectado e arquivos do Excel em Windows-1252 também são lidos. |

## Remoção

A remoção apaga o documento e todos os trechos do Neo4j. O arquivo também é apagado do disco, mas só se estiver dentro da pasta `documentos/`. Documentos ingeridos pela linha de comando a partir de outra pasta saem só do banco.
