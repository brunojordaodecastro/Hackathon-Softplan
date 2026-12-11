# Identidade visual

O frontend segue o guia "Visual Softplan", com as cores, a fonte e as formas da home de softplan.com.br. É só a identidade visual: o protótipo não usa o logo nem se apresenta como produto oficial. Os tokens ficam em `src/index.css`.

## Fonte

Usa a Sora, que vem do pacote `@fontsource-variable/sora` e funciona offline.

| Uso | Tamanho / linha | Peso |
| --- | --- | --- |
| Texto | 16px / 24px | 400 |
| Texto secundário | 14px / 20px | 400 |
| Títulos, botões, abas | 14 a 20px | 600 |

## Cores

| Token | Hex | Uso no protótipo |
| --- | --- | --- |
| `--sp-primaria` | `#5C5CFF` | Botões, aba ativa, links, lotes prontos |
| `--sp-escuro` | `#181A29` | Cabeçalho, títulos, texto principal |
| `--sp-texto-forte` | `#2B2E49` | Rótulos, tags neutras |
| `--sp-texto` | `#44486B` | Texto secundário, fontes citadas |
| `--sp-cinza` | `#9FA3B9` | Bordas tracejadas, botões desabilitados |
| `--sp-azul-claro` | `#C3D1F3` | Subtítulo e abas sobre o cabeçalho escuro |
| `--sp-lavanda` | `#D9D9FC` | Bordas de campos, destaques suaves, cartão do imóvel |
| `--sp-fundo` | `#F1F2F7` | Fundo da página e blocos internos |
| `--sp-branco` | `#FFFFFF` | Cards |

Cores de status (escolhidas para combinar com a paleta; não são da Softplan):

| Status no backend | Rótulo | Fundo / texto |
| --- | --- | --- |
| `passou` | Pronto / Passou nas regras testadas | `#DDF5E7` / `#146C3A` |
| `alerta` | Revisão de mapa | `#FFE9D6` / `#8A4B00` |
| `pendente` | Impede o CIB / Com pendência | `#FDE2E2` / `#9B1C1C` |

## Formas

- **Cards:** brancos sobre o fundo, sem sombra, com canto diagonal (superior esquerdo e inferior direito).
  - `25px 0` nos painéis;
  - `15px 0` nos blocos internos;
  - `40px 0` (`--sp-raio-card`) disponível para destaques.
- **Botões e campos:** canto de 4px. Os botões usam padding `12px 24px`.
- **Tags e chips:** pílula (`9999px`).
- **Ícones e avatares:** círculo.
- **Foco:** contorno de 2px na cor primária.

O tema escuro foi removido, porque o guia é só claro.
