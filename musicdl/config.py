import json
import os
import threading

PASTA_CONFIG = os.path.join(os.path.expanduser("~"), ".music_downloader")
ARQUIVO_CONFIG = os.path.join(PASTA_CONFIG, "config.json")

PADRAO = {
    "diretorio_base": os.path.join(os.path.expanduser("~"), "Downloads", "Musicas"),
    # Spotify (login opcional via PKCE para playlists com mais de 100 músicas)
    "spotify_client_id": "",
    "spotify_redirect_uri": "http://127.0.0.1:8888/callback",
    "spotify_token": {},
    # Validação
    "limiar_ok": 72,
    "limiar_minimo": 50,
    # IA local (Ollama)
    "ia_ativa": False,
    "ia_url": "http://127.0.0.1:11434",
    "ia_modelo": "qwen2.5:3b",
}

_lock = threading.Lock()


def carregar():
    dados = dict(PADRAO)
    try:
        with open(ARQUIVO_CONFIG, "r", encoding="utf-8") as f:
            dados.update(json.load(f))
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    return dados


def salvar(dados):
    with _lock:
        os.makedirs(PASTA_CONFIG, exist_ok=True)
        tmp = ARQUIVO_CONFIG + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, indent=2)
        os.replace(tmp, ARQUIVO_CONFIG)
