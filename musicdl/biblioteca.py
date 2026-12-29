"""Manifesto de downloads por playlist, tags ID3 e capas.

Cada pasta de playlist recebe:
  .biblioteca.json  -> dados de cada faixa (Spotify x YouTube, score, status)
  .capas/           -> miniaturas usadas pela interface da biblioteca
"""
import io
import json
import os
import threading

import requests

NOME_MANIFESTO = ".biblioteca.json"
PASTA_CAPAS = ".capas"
TAM_MINI = 112

_locks = {}
_locks_guard = threading.Lock()

try:
    from PIL import Image
except ImportError:
    Image = None

try:
    from mutagen.id3 import APIC, COMM, ID3, TALB, TIT2, TPE1, TXXX, ID3NoHeaderError
    from mutagen.mp3 import MP3
except ImportError:
    ID3 = None


def _lock(pasta):
    chave = os.path.normcase(os.path.abspath(pasta))
    with _locks_guard:
        return _locks.setdefault(chave, threading.RLock())


# ---------------------------------------------------------------------------
# Manifesto
# ---------------------------------------------------------------------------
def carregar_manifesto(pasta):
    try:
        with open(os.path.join(pasta, NOME_MANIFESTO), "r", encoding="utf-8") as f:
            dados = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        dados = {}
    dados.setdefault("faixas", {})
    return dados


def salvar_manifesto(pasta, dados):
    caminho = os.path.join(pasta, NOME_MANIFESTO)
    tmp = caminho + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
    os.replace(tmp, caminho)


def registrar_faixa(pasta, arquivo, dados, playlist=None, origem=None):
    with _lock(pasta):
        man = carregar_manifesto(pasta)
        if playlist:
            man["playlist"] = playlist
        if origem:
            man["origem"] = origem
        man["faixas"][arquivo] = dados
        salvar_manifesto(pasta, man)


def atualizar_faixa(pasta, arquivo, **campos):
    with _lock(pasta):
        man = carregar_manifesto(pasta)
        man["faixas"].setdefault(arquivo, {}).update(campos)
        salvar_manifesto(pasta, man)


def remover_faixa(pasta, arquivo, apagar_arquivo=True):
    with _lock(pasta):
        man = carregar_manifesto(pasta)
        man["faixas"].pop(arquivo, None)
        salvar_manifesto(pasta, man)
    if apagar_arquivo:
        for caminho in (os.path.join(pasta, arquivo), caminho_mini_capa(pasta, arquivo)):
            try:
                os.remove(caminho)
            except OSError:
                pass


def spotify_ids_baixados(pasta):
    man = carregar_manifesto(pasta)
    ids = set()
    for arquivo, d in man["faixas"].items():
        if d.get("spotify_id") and os.path.exists(os.path.join(pasta, arquivo)):
            ids.add(d["spotify_id"])
    return ids


# ---------------------------------------------------------------------------
# Capas e tags
# ---------------------------------------------------------------------------
def baixar_imagem(url):
    if not url:
        return None
    try:
        resp = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        if resp.ok and resp.content:
            return resp.content
    except Exception:
        pass
    return None


def preparar_capa(dados_imagem, tamanho=600):
    """Recorta no centro em formato quadrado. Retorna (jpeg_grande, jpeg_mini)."""
    if not dados_imagem or Image is None:
        return dados_imagem, None
    try:
        img = Image.open(io.BytesIO(dados_imagem)).convert("RGB")
        w, h = img.size
        lado = min(w, h)
        img = img.crop(((w - lado) // 2, (h - lado) // 2, (w - lado) // 2 + lado, (h - lado) // 2 + lado))
        grande = img.resize((min(tamanho, lado), min(tamanho, lado)), Image.LANCZOS)
        buf_g = io.BytesIO()
        grande.save(buf_g, "JPEG", quality=90)
        mini = img.resize((TAM_MINI, TAM_MINI), Image.LANCZOS)
        buf_m = io.BytesIO()
        mini.save(buf_m, "JPEG", quality=85)
        return buf_g.getvalue(), buf_m.getvalue()
    except Exception:
        return dados_imagem, None


def caminho_mini_capa(pasta, arquivo):
    return os.path.join(pasta, PASTA_CAPAS, os.path.splitext(arquivo)[0] + ".jpg")


def salvar_mini_capa(pasta, arquivo, dados_jpeg):
    if not dados_jpeg:
        return
    caminho = caminho_mini_capa(pasta, arquivo)
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    with open(caminho, "wb") as f:
        f.write(dados_jpeg)


def aplicar_tags(caminho_mp3, titulo, artista, album=None, capa_jpeg=None, comentario=None, url_origem=None):
    if ID3 is None:
        return False
    try:
        try:
            tags = ID3(caminho_mp3)
        except ID3NoHeaderError:
            tags = ID3()
        for chave in ("TIT2", "TPE1", "COMM", "TXXX:Fonte"):
            tags.delall(chave)
        tags.add(TIT2(encoding=3, text=titulo))
        tags.add(TPE1(encoding=3, text=artista))
        if album:
            tags.delall("TALB")
            tags.add(TALB(encoding=3, text=album))
        if comentario:
            tags.add(COMM(encoding=3, lang="por", desc="", text=comentario))
        if url_origem:
            tags.add(TXXX(encoding=3, desc="Fonte", text=url_origem))
        if capa_jpeg:
            tags.delall("APIC")
            tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=capa_jpeg))
        tags.save(caminho_mp3, v2_version=3)
        return True
    except Exception:
        return False


def extrair_capa_mp3(caminho_mp3):
    if ID3 is None:
        return None
    try:
        apics = ID3(caminho_mp3).getall("APIC")
        return apics[0].data if apics else None
    except Exception:
        return None


def ler_tags_basicas(caminho_mp3):
    info = {"titulo": None, "artista": None, "duracao": None}
    if ID3 is None:
        return info
    try:
        tags = ID3(caminho_mp3)
        if tags.get("TIT2"):
            info["titulo"] = str(tags["TIT2"].text[0])
        if tags.get("TPE1"):
            info["artista"] = str(tags["TPE1"].text[0])
    except Exception:
        pass
    try:
        info["duracao"] = MP3(caminho_mp3).info.length
    except Exception:
        pass
    return info


def obter_mini_capa(pasta, arquivo):
    """Caminho da miniatura; gera a partir da capa embutida no MP3 se ainda não existir."""
    caminho = caminho_mini_capa(pasta, arquivo)
    if os.path.exists(caminho):
        return caminho
    capa = extrair_capa_mp3(os.path.join(pasta, arquivo))
    if capa:
        _, mini = preparar_capa(capa)
        if mini:
            salvar_mini_capa(pasta, arquivo, mini)
            return caminho
    return None


# ---------------------------------------------------------------------------
# Listagem para a interface
# ---------------------------------------------------------------------------
def listar_playlists(base):
    resultado = []
    if not os.path.isdir(base):
        return resultado
    for nome in sorted(os.listdir(base), key=str.lower):
        pasta = os.path.join(base, nome)
        if not os.path.isdir(pasta) or nome.startswith("."):
            continue
        mp3s = [f for f in os.listdir(pasta) if f.lower().endswith(".mp3")]
        if not mp3s:
            continue
        man = carregar_manifesto(pasta)
        avisos = sum(1 for f in mp3s if (man["faixas"].get(f) or {}).get("status") == "aviso")
        resultado.append({"nome": nome, "pasta": pasta, "total": len(mp3s), "avisos": avisos})
    return resultado


def listar_faixas(pasta):
    man = carregar_manifesto(pasta)
    faixas = []
    for arquivo in sorted(os.listdir(pasta), key=str.lower):
        if not arquivo.lower().endswith(".mp3"):
            continue
        d = dict(man["faixas"].get(arquivo) or {})
        if not d.get("titulo"):
            tags = ler_tags_basicas(os.path.join(pasta, arquivo))
            d.setdefault("titulo", tags["titulo"] or os.path.splitext(arquivo)[0])
            d.setdefault("artista", tags["artista"] or "")
            d.setdefault("duracao_arquivo", tags["duracao"])
            d.setdefault("status", "sem_validacao")
        d["arquivo"] = arquivo
        d["caminho"] = os.path.join(pasta, arquivo)
        faixas.append(d)
    return faixas
