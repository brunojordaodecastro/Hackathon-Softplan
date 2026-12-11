"""Chatbot RAG: busca nos documentos + resposta do OLMoE (Ollama) em portugues."""

from backend.chatbot.agente import AgenteChat, RespostaAgente
from backend.chatbot.config import ConfigChat
from backend.chatbot.historico import HistoricoSessoes
from backend.chatbot.idioma import parece_portugues
from backend.chatbot.ollama import ClienteOllama, ErroChat, RespostaChat
from backend.chatbot.prompts import TrechoContexto, montar_contexto, montar_mensagens

__all__ = [
    "AgenteChat",
    "ClienteOllama",
    "ConfigChat",
    "ErroChat",
    "HistoricoSessoes",
    "RespostaAgente",
    "RespostaChat",
    "TrechoContexto",
    "montar_contexto",
    "montar_mensagens",
    "parece_portugues",
]
