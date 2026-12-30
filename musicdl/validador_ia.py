"""Validação opcional com modelo de linguagem local via Ollama (https://ollama.com).

Só é consultado nos casos duvidosos (score heurístico abaixo do limiar de OK),
para não deixar o processo lento. O modelo recebe a faixa do Spotify e os
melhores candidatos do YouTube e responde em JSON qual deles (se algum) é a
mesma gravação.
"""
import json

import requests

from .util import formatar_tempo

PROMPT_SISTEMA = (
    "Você é um verificador de músicas para um DJ. Recebe uma faixa do Spotify e uma lista "
    "numerada de vídeos do YouTube. Decida qual vídeo é a MESMA gravação (mesma música, mesmo "
    "artista e mesma versão/remix). Rejeite: covers, karaokê, ao vivo (se a original não for), "
    "slowed/sped up/nightcore, remixes diferentes do solicitado, compilações, vídeos de reação/tutorial e "
    "qualquer coisa que não seja música. Pequenas diferenças de duração (clipe com intro) são "
    "aceitáveis. Responda SOMENTE com JSON no formato "
    '{"indice": <número do vídeo ou -1 se nenhum servir>, "confianca": <0-100>, "motivo": "<curto>"}'
)


def testar_conexao(url):
    """Retorna lista de modelos instalados ou lança exceção."""
    resp = requests.get(url.rstrip("/") + "/api/tags", timeout=5)
    resp.raise_for_status()
    return [m.get("name") for m in resp.json().get("models", [])]


def escolher_candidato(url, modelo, faixa, candidatos, timeout=90, prefere_extended=False):
    """Retorna dict {indice, confianca, motivo} (indice relativo à lista) ou None em erro."""
    linhas = []
    for i, c in enumerate(candidatos, 1):
        linhas.append(f"{i}. título=\"{c.get('titulo')}\" | canal=\"{c.get('canal') or '-'}\" | "
                      f"duração={formatar_tempo(c.get('duracao'))}")
    extra = (
        "\nPreferência do DJ: priorize a versão Extended Mix / Original Mix / Club Mix se disponível "
        "(ela é naturalmente mais longa que a versão Radio Edit do Spotify)."
        if prefere_extended else ""
    )
    pergunta = (
        f"Faixa do Spotify: título=\"{faixa['titulo']}\" | artistas=\"{faixa.get('artista')}\" | "
        f"duração={formatar_tempo(faixa.get('duracao'))}{extra}\n\nVídeos:\n" + "\n".join(linhas)
    )
    try:
        resp = requests.post(url.rstrip("/") + "/api/chat", json={
            "model": modelo,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0},
            "messages": [
                {"role": "system", "content": PROMPT_SISTEMA},
                {"role": "user", "content": pergunta},
            ],
        }, timeout=timeout)
        resp.raise_for_status()
        conteudo = resp.json().get("message", {}).get("content", "")
        dados = json.loads(conteudo)
        indice = int(dados.get("indice", -1))
        if indice < 1 or indice > len(candidatos):
            indice = -1
        return {
            "indice": indice - 1 if indice > 0 else -1,
            "confianca": float(dados.get("confianca", 0) or 0),
            "motivo": str(dados.get("motivo", ""))[:200],
        }
    except Exception:
        return None
