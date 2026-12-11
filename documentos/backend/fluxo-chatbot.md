# Fluxo do chatbot

O agente recebe a pergunta, busca os trechos, monta o prompt e devolve a resposta em português com as fontes.

## Passo a passo

1. **A pergunta chega** com o texto, o modelo escolhido e o id da sessão. Pergunta vazia é recusada.
2. **Escolha do modelo.** Se o modelo pedido não estiver instalado no Ollama, ou não for um modelo de chat, vale o modelo padrão (OLMoE).
3. **Busca.** O agente chama a busca e recebe até 10 trechos ordenados. Se a busca falhar, ele segue sem trechos e registra o aviso.
4. **Histórico da sessão.** Entram as últimas 3 perguntas e respostas da mesma sessão. Cada resposta guardada é cortada em 600 caracteres, para não ocupar o contexto. Sem id de sessão, cada pedido é uma conversa nova.
5. **Cálculo do espaço.** O OLMoE só aceita 4096 tokens. Desse total saem 512 tokens para a resposta e 256 de folga. O resto é convertido em caracteres usando uma estimativa conservadora de 2,5 caracteres por token. Depois são descontados as instruções, a pergunta e o histórico.
6. **Montagem do contexto.** Os trechos entram em ordem de relevância, numerados [1], [2] e assim por diante, cada um com o nome do arquivo e a posição. Quando o próximo não cabe inteiro, ele entra cortado (se sobrar espaço útil) e a montagem para. O primeiro trecho sempre entra.
7. **Mensagens enviadas ao modelo:**
   - as instruções do sistema;
   - o histórico;
   - os trechos, a pergunta e um lembrete final: "Responda em português do Brasil".
8. **Resposta do modelo.** A temperatura é 0,2, para ficar fiel aos trechos.
9. **Conferência do idioma.** Se a resposta não parece português, ela é refeita uma vez com temperatura 0 e uma instrução mais forte. Se continuar em outro idioma, a resposta vai assim mesmo, com um aviso.
10. **Conferência do contexto.** Se o prompt chegou ao limite de 4096 tokens, entra um aviso de que ele pode ter sido cortado.
11. **Saída.** A resposta vai com os trechos usados, o modelo, os avisos, o tempo das etapas e quantos trechos a busca recuperou.

## O que as instruções pedem ao modelo

- Responder sempre em português do Brasil, mesmo que a pergunta ou os trechos estejam em outro idioma.
- Usar apenas os trechos. Se a resposta não estiver neles, dizer que não encontrou a informação nos documentos.
- Citar o número do trecho entre colchetes quando usar um.
- Ser direto e responder cumprimentos de forma breve.

## Como o idioma é detectado

É uma contagem de palavras frequentes de cada idioma. Palavras que existem igual em português e espanhol (como "que", "de" e "para") não contam. Os caracteres ã, õ e ç contam para o português, e ñ, ¿ e ¡ contam para o espanhol. Textos curtos demais para decidir, como "OK" ou "8084", contam como português, para não refazer respostas sem motivo. A ideia foi pegar o caso visto nos testes, em que o OLMoE respondia em espanhol.

## Limitação principal

Dos 10 trechos de 1024 tokens que a busca entrega, cabem cerca de 2 no prompt. A ordem por relevância garante que entram os melhores. Para aproveitar mais trechos, é preciso cortar a ingestão em trechos menores ou trocar por um modelo de chat com contexto maior.
