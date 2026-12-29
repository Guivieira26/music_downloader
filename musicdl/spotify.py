"""Leitura de playlists/álbuns/faixas do Spotify.

Estratégias (em ordem):
1. API oficial do Spotify com login do usuário (Authorization Code + PKCE).
   Sem limite de faixas. Requer um Client ID criado em developer.spotify.com.
2. Página pública "embed" (sem login). Limitada às primeiras 100 faixas.
3. Links de faixas individuais (open.spotify.com/track/...). Sem limite: no app
   desktop do Spotify, abra a playlist, Ctrl+A e Ctrl+C copia o link de todas.
"""
import base64
import hashlib
import json
import re
import secrets
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

import requests
from bs4 import BeautifulSoup

from .util import sanitizar_nome

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
LIMITE_EMBED = 100
_RE_LINK = re.compile(
    r"(?:open\.spotify\.com/(?:intl-[a-zA-Z-]+/)?(playlist|album|track)/|spotify:(playlist|album|track):)([A-Za-z0-9]+)"
)


def identificar_link(url):
    """Retorna (tipo, id) para links do Spotify ou (None, None)."""
    m = _RE_LINK.search(url or "")
    if not m:
        return None, None
    return (m.group(1) or m.group(2)), m.group(3)


def _faixa(id_, titulo, artistas, duracao_ms=None, capa_url=None, album=None):
    artistas = [a.strip() for a in artistas if a and a.strip()]
    return {
        "id": id_,
        "titulo": (titulo or "").strip(),
        "artistas": artistas,
        "artista": ", ".join(artistas),
        "duracao": (duracao_ms / 1000.0) if duracao_ms else None,
        "capa_url": capa_url,
        "album": album,
    }


def _maior_imagem(lista, chave_url="url"):
    if not lista:
        return None
    try:
        lista = sorted(lista, key=lambda i: (i.get("width") or i.get("maxWidth") or 0), reverse=True)
    except Exception:
        pass
    return lista[0].get(chave_url)


# ---------------------------------------------------------------------------
# Embed (sem login)
# ---------------------------------------------------------------------------
def _ler_embed(tipo, id_):
    resp = requests.get(f"https://open.spotify.com/embed/{tipo}/{id_}", headers=HEADERS, timeout=20)
    if resp.status_code != 200:
        raise Exception(f"Erro ao acessar Spotify Embed ({resp.status_code})")
    soup = BeautifulSoup(resp.text, "html.parser")
    tag = soup.find("script", id="__NEXT_DATA__")
    if not tag or not tag.string:
        raise Exception("Não foi possível ler os dados do Spotify (estrutura da página mudou?)")
    data = json.loads(tag.string)
    return data.get("props", {}).get("pageProps", {}).get("state", {}).get("data", {}).get("entity", {}) or {}


def _capa_entity(entity):
    img = _maior_imagem((entity.get("visualIdentity") or {}).get("image") or [])
    if not img:
        img = _maior_imagem((entity.get("coverArt") or {}).get("sources") or [])
    return img


def _id_de_uri(uri):
    return uri.split(":")[-1] if uri else None


def obter_colecao_embed(tipo, id_):
    entity = _ler_embed(tipo, id_)
    nome = entity.get("title") or entity.get("name") or f"Spotify_{tipo}"
    capa_colecao = _capa_entity(entity) if tipo == "album" else None
    faixas = []
    for item in entity.get("trackList", []) or []:
        titulo = (item.get("title") or "").strip()
        if not titulo:
            continue
        artistas = [a for a in re.split(r",\s*", item.get("subtitle") or "")]
        faixas.append(_faixa(_id_de_uri(item.get("uri")), titulo, artistas, item.get("duration"),
                             capa_colecao, nome if tipo == "album" else None))
    return sanitizar_nome(nome), faixas


def obter_faixa_embed(id_):
    entity = _ler_embed("track", id_)
    artistas = [a.get("name", "") for a in entity.get("artists") or []]
    if not artistas and entity.get("subtitle"):
        artistas = re.split(r",\s*", entity["subtitle"])
    return _faixa(id_, entity.get("title") or entity.get("name"), artistas,
                  entity.get("duration"), _capa_entity(entity))


def obter_capa_oembed(track_id):
    """Capa do álbum via endpoint público oEmbed do Spotify."""
    if not track_id:
        return None
    try:
        resp = requests.get("https://open.spotify.com/oembed",
                            params={"url": f"https://open.spotify.com/track/{track_id}"},
                            headers=HEADERS, timeout=15)
        if resp.ok:
            return resp.json().get("thumbnail_url")
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# API oficial com login (PKCE)
# ---------------------------------------------------------------------------
class SpotifyAuth:
    ESCOPOS = "playlist-read-private playlist-read-collaborative"

    def __init__(self, config, salvar_config):
        self.config = config
        self.salvar_config = salvar_config
        self._lock = threading.Lock()

    @property
    def client_id(self):
        return (self.config.get("spotify_client_id") or "").strip()

    @property
    def redirect_uri(self):
        return self.config.get("spotify_redirect_uri") or "http://127.0.0.1:8888/callback"

    def logado(self):
        tok = self.config.get("spotify_token") or {}
        return bool(self.client_id and tok.get("refresh_token"))

    def sair(self):
        self.config["spotify_token"] = {}
        self.salvar_config(self.config)

    def _salvar_token(self, dados):
        tok = dict(self.config.get("spotify_token") or {})
        tok["access_token"] = dados["access_token"]
        tok["expires_at"] = time.time() + int(dados.get("expires_in", 3600)) - 60
        if dados.get("refresh_token"):
            tok["refresh_token"] = dados["refresh_token"]
        self.config["spotify_token"] = tok
        self.salvar_config(self.config)

    def login(self, timeout=180):
        """Abre o navegador para login e aguarda o retorno no redirect local."""
        if not self.client_id:
            raise Exception("Informe o Client ID do Spotify nas Configurações.")
        verifier = secrets.token_urlsafe(64)[:128]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        state = secrets.token_urlsafe(16)
        redir = urllib.parse.urlparse(self.redirect_uri)
        resultado = {}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self_h):
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(self_h.path).query)
                if "code" in qs or "error" in qs:
                    resultado.update({k: v[0] for k, v in qs.items()})
                self_h.send_response(200)
                self_h.send_header("Content-Type", "text/html; charset=utf-8")
                self_h.end_headers()
                msg = "Login concluído! Pode fechar esta aba e voltar ao app." if "code" in qs else "Falha no login."
                self_h.wfile.write(f"<html><body style='font-family:sans-serif'><h2>{msg}</h2></body></html>".encode("utf-8"))

            def log_message(self_h, *args):
                pass

        servidor = HTTPServer((redir.hostname or "127.0.0.1", redir.port or 8888), Handler)
        servidor.timeout = 1
        params = {
            "response_type": "code",
            "client_id": self.client_id,
            "scope": self.ESCOPOS,
            "redirect_uri": self.redirect_uri,
            "code_challenge_method": "S256",
            "code_challenge": challenge,
            "state": state,
        }
        webbrowser.open("https://accounts.spotify.com/authorize?" + urllib.parse.urlencode(params))
        limite = time.time() + timeout
        try:
            while not resultado and time.time() < limite:
                servidor.handle_request()
        finally:
            servidor.server_close()

        if not resultado:
            raise Exception("Tempo esgotado aguardando o login no navegador.")
        if resultado.get("error"):
            raise Exception(f"Spotify recusou o login: {resultado['error']}")
        if resultado.get("state") != state:
            raise Exception("Resposta de login inválida (state diferente).")

        resp = requests.post("https://accounts.spotify.com/api/token", data={
            "grant_type": "authorization_code",
            "code": resultado["code"],
            "redirect_uri": self.redirect_uri,
            "client_id": self.client_id,
            "code_verifier": verifier,
        }, timeout=20)
        if not resp.ok:
            raise Exception(f"Erro ao obter token ({resp.status_code}): {resp.text[:200]}")
        self._salvar_token(resp.json())

    def token(self):
        with self._lock:
            tok = self.config.get("spotify_token") or {}
            if tok.get("access_token") and tok.get("expires_at", 0) > time.time():
                return tok["access_token"]
            if not tok.get("refresh_token"):
                raise Exception("Não logado no Spotify.")
            resp = requests.post("https://accounts.spotify.com/api/token", data={
                "grant_type": "refresh_token",
                "refresh_token": tok["refresh_token"],
                "client_id": self.client_id,
            }, timeout=20)
            if not resp.ok:
                raise Exception(f"Sessão do Spotify expirada, faça login novamente ({resp.status_code}).")
            self._salvar_token(resp.json())
            return self.config["spotify_token"]["access_token"]

    def get(self, url, params=None):
        for _ in range(5):
            resp = requests.get(url, params=params, headers={"Authorization": f"Bearer {self.token()}"}, timeout=20)
            if resp.status_code == 429:
                time.sleep(min(int(resp.headers.get("Retry-After", "2")), 30))
                continue
            return resp
        return resp

    def usuario(self):
        resp = self.get("https://api.spotify.com/v1/me")
        if resp.ok:
            d = resp.json()
            return d.get("display_name") or d.get("id")
        return None

    def obter_playlist(self, playlist_id):
        base = f"https://api.spotify.com/v1/playlists/{playlist_id}"
        meta = self.get(base, params={"fields": "name"})
        if not meta.ok:
            raise Exception(f"API Spotify respondeu {meta.status_code} ao ler a playlist")
        nome = meta.json().get("name") or "Spotify_Playlist"

        faixas = []
        url = base + "/items"
        params = {"limit": 50, "additional_types": "track"}
        resp = self.get(url, params=params)
        if resp.status_code == 404:  # endpoint antigo
            url = base + "/tracks"
            resp = self.get(url, params=params)
        while True:
            if not resp.ok:
                raise Exception(f"API Spotify respondeu {resp.status_code} ao listar faixas")
            dados = resp.json()
            for entrada in dados.get("items", []):
                t = entrada.get("item") or entrada.get("track") or {}
                if not t or t.get("type", "track") != "track" or t.get("is_local"):
                    continue
                album = t.get("album") or {}
                faixas.append(_faixa(t.get("id"), t.get("name"),
                                     [a.get("name", "") for a in t.get("artists", [])],
                                     t.get("duration_ms"), _maior_imagem(album.get("images") or []),
                                     album.get("name")))
            if not dados.get("next"):
                break
            resp = self.get(dados["next"])
        return sanitizar_nome(nome), faixas


# ---------------------------------------------------------------------------
# Fachada
# ---------------------------------------------------------------------------
def obter_colecao(url, auth=None, log=print):
    """Retorna dict {nome, faixas, truncado, fonte} para playlist/álbum."""
    tipo, id_ = identificar_link(url)
    if tipo not in ("playlist", "album"):
        raise Exception("Link do Spotify não é playlist nem álbum.")

    if tipo == "playlist" and auth is not None and auth.logado():
        try:
            nome, faixas = auth.obter_playlist(id_)
            return {"nome": nome, "faixas": faixas, "truncado": False, "fonte": "API oficial"}
        except Exception as e:
            log(f"⚠️ API do Spotify falhou ({e}). Usando leitura pública (máx. {LIMITE_EMBED} faixas)...")

    nome, faixas = obter_colecao_embed(tipo, id_)
    truncado = tipo == "playlist" and len(faixas) >= LIMITE_EMBED
    return {"nome": nome, "faixas": faixas, "truncado": truncado, "fonte": "embed público"}
