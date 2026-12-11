# Amostra cadastral de São Bento do Sul (SC)

Dados públicos consultados em 11/12/2026 no serviço geográfico da Prefeitura de São Bento do Sul.

- cadastro_imobiliario.csv contém cinco registros ativos classificados como Terreno e cinco classificados como Unidade, conforme o domínio municipal. A seleção foi feita para demonstração e não representa a composição do município.
- lotes.geojson contém um polígono para cada registro selecionado. As coordenadas foram solicitadas em WGS 84 (EPSG:4326).
- Para associar os arquivos, use o campo geolot como texto. O geolot é um identificador da base municipal.
- A área SIG do lote e as áreas do cadastro são campos distintos mantidos conforme a consulta. O enquadramento dos tipos e das áreas nas regras do Sinter requer um de-para. O recorte não inclui todos os campos exigidos pelo Sinter.
- Os arquivos preservam os valores da consulta. Para demonstrar inconsistências simuladas, altere uma cópia e use o original como referência.

## Fontes oficiais
- Cadastro Imobiliário: https://geo.saobentodosul.sc.gov.br/server/rest/services/integracao/Cadastro_Imobiliario/MapServer/14
- Lotes: https://geo.saobentodosul.sc.gov.br/server/rest/services/integracao/Cadastro_Imobiliario/MapServer/0
