"""Pontuação de similaridade entre a faixa do Spotify e um candidato do YouTube.

Score de 0 a 100 combinando:
  * similaridade do título (40 pts)
  * presença/semelhança do(s) artista(s) no título ou canal (30 pts)
  * diferença de duração em relação ao Spotify (30 pts)
  + bônus (canal "- Topic", YouTube Music, "official audio")
  - penalidades (live, cover, karaoke, slowed, nightcore, 1 hora, remix não pedido...)
"""
import re
import unicodedata

try:
    from rapidfuzz import fuzz as _fuzz

    def _ratio(a, b):
        return _fuzz.ratio(a, b) / 100.0

    def _token_set(a, b):
        return _fuzz.token_set_ratio(a, b) / 100.0

    def _partial(a, b):
        return _fuzz.partial_ratio(a, b) / 100.0
except ImportError:  # fallback sem dependência extra
    from difflib import SequenceMatcher

    def _ratio(a, b):
        return SequenceMatcher(None, a, b).ratio()

    def _token_set(a, b):
        ta, tb = set(a.split()), set(b.split())
        if not ta or not tb:
            return 0.0
        inter = " ".join(sorted(ta & tb))
        sa = (inter + " " + " ".join(sorted(ta - tb))).strip()
        sb = (inter + " " + " ".join(sorted(tb - ta))).strip()
        return max(_ratio(inter, sa), _ratio(inter, sb), _ratio(sa, sb)) if inter else _ratio(sa, sb)

    def _partial(a, b):
        curto, longo = (a, b) if len(a) <= len(b) else (b, a)
        if not curto:
            return 0.0
        melhor = 0.0
        for i in range(0, max(1, len(longo) - len(curto) + 1)):
            melhor = max(melhor, _ratio(curto, longo[i:i + len(curto)]))
            if melhor == 1.0:
                break
        return melhor


STATUS_OK = "ok"
STATUS_OK_IA = "ok_ia"
STATUS_AVISO = "aviso"
STATUS_OK_MANUAL = "ok_manual"
STATUS_SEM_VALIDACAO = "sem_validacao"

# palavra -> penalidade (aplicada só se a palavra NÃO estiver no título do Spotify)
PENALIDADES = {
    "live": 35, "ao vivo": 35, "en vivo": 35, "concert": 25, "show completo": 45,
    "cover": 45, "karaoke": 50, "instrumental": 35, "acapella": 35, "a capella": 35,
    "reaction": 50, "react": 40, "reagindo": 50, "tutorial": 50, "aula": 40, "lesson": 50,
    "how to": 45, "como tocar": 50, "piano": 20, "guitar": 15, "drum": 15, "bass boosted": 30,
    "slowed": 40, "reverb": 30, "sped up": 40, "speed up": 40, "nightcore": 50, "8d": 40,
    "1 hour": 50, "1 hora": 50, "10 hours": 50, "loop": 25, "full album": 50,
    "album completo": 50, "mashup": 25, "bootleg": 15, "megamix": 35, "medley": 35,
    "dj set": 45, "podcast": 50, "interview": 50, "entrevista": 50, "trailer": 50,
    "teaser": 40, "preview": 30, "snippet": 35, "type beat": 50, "remix": 25, "rework": 15,
    "parody": 45, "parodia": 45, "shorts": 30, "tiktok": 15, "set mix": 40,
}

RUIDO_TITULO = [
    r"official\s*(music\s*)?(video|audio|visualizer|lyric(s)?\s*video)", r"video\s*oficial",
    r"clipe\s*oficial", r"audio\s*oficial", r"lyric(s)?\s*video", r"lyrics?", r"letra",
    r"visualizer", r"\bhd\b", r"\b4k\b", r"\bhq\b", r"\bmv\b", r"\bm/v\b", r"official",
    r"oficial", r"\baudio\b", r"\bvideo\b", r"\bclipe\b",
]

GENERICOS_VERSAO = {"original", "mix", "edit", "version", "versao", "radio", "extended",
                    "remaster", "remastered", "mono", "stereo", "the", "a", "de", "by",
                    "at", "in", "from", "of", "ao", "no", "na", "em", "do", "da"}
VERSAO_EXIGIDA = re.compile(r"remix|vip|bootleg|rework|flip|dub|live|acoustic|acustico|ao vivo|"
                            r"instrumental|slowed|sped up|cover|mashup|edit", re.I)
PADRAO_EXTENDED = re.compile(
    r"\b(extended(\s+(mix|version|edit))?|original\s+mix|club\s+(mix|edit|version)|full\s+(mix|version)|ext\s+mix)\b",
    re.I,
)


def eh_extended(titulo):
    return bool(PADRAO_EXTENDED.search(normalizar(titulo)))


def normalizar(texto):
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = "".join(c for c in texto if not unicodedata.combining(c)).lower()
    texto = texto.replace("&", " and ").replace("$", "s")
    texto = re.sub(r"[^a-z0-9]+", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


def _contem(texto_norm, termo_norm):
    return bool(termo_norm) and re.search(rf"(?:^| ){re.escape(termo_norm)}(?: |$)", texto_norm) is not None


def separar_titulo(titulo):
    """Divide 'Nome (feat. X) - Y Remix' em (núcleo, [segmentos de versão])."""
    t = titulo or ""
    t = re.sub(r"[\(\[]\s*(feat|ft|with|part)\.?\s[^\)\]]*[\)\]]", " ", t, flags=re.I)
    t = re.sub(r"\s(feat|ft)\.?\s.*$", " ", t, flags=re.I)
    versoes = re.findall(r"[\(\[]([^\)\]]+)[\)\]]", t)
    t = re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", t)
    partes = re.split(r"\s[-–—]\s", t)
    nucleo = partes[0]
    versoes += partes[1:]
    versoes = [v for v in versoes if not re.search(r"remaster|\b(19|20)\d\d\b\s*(version|versao)?$", v, re.I)
               or VERSAO_EXIGIDA.search(v)]
    return nucleo.strip(), [v.strip() for v in versoes if v.strip()]


def termos_versao_exigidos(versoes):
    """Tokens que precisam aparecer no candidato (ex.: 'tiesto remix' -> {'tiesto', 'remix'})."""
    exigidos = set()
    for v in versoes:
        if VERSAO_EXIGIDA.search(v):
            for tok in normalizar(v).split():
                if tok not in GENERICOS_VERSAO and len(tok) > 1:
                    exigidos.add(tok)
            if re.search(r"remix", v, re.I):
                exigidos.add("remix")
    return exigidos


def _limpar_titulo_candidato(titulo_cand, artistas_norm, remover_extended=False):
    t = normalizar(titulo_cand)
    for padrao in RUIDO_TITULO:
        t = re.sub(padrao, " ", t)
    if remover_extended:
        t = PADRAO_EXTENDED.sub(" ", t)
    for art in artistas_norm:
        if art:
            t = re.sub(rf"(?:^| ){re.escape(art)}(?: |$)", " ", t)
    t = re.sub(r"\b(feat|ft|featuring|part|prod|x|e|and|com)\b", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _nota_duracao(dur_sp, dur_cand, prefere_extended, cand_tem_extended):
    """Retorna (nota 0..1, penalidade extra)."""
    if not dur_sp or not dur_cand:
        return None, 0
    if prefere_extended:
        teto_ext = max(dur_sp * 3.2, 600)
        if cand_tem_extended and dur_sp * 0.9 <= dur_cand <= teto_ext:
            return 1.0, 0
        # Versões extended/club sem o rótulo no título costumam durar ~1.2x a 2.6x a Radio Edit
        if dur_sp < dur_cand <= min(dur_sp * 2.6, 540):
            return 0.85, 0
    d = abs(dur_sp - dur_cand)
    if d <= 2:
        return 1.0, 0
    if d <= 5:
        return 0.95, 0
    if d <= 10:
        return 0.85, 0
    if d <= 20:
        return 0.6, 0
    if d <= 40:
        return 0.3, 0
    if d <= 90:
        return 0.1, 5
    return 0.0, 20


def pontuar(faixa, cand, prefere_extended=False, prefere_radio=False):
    """Calcula score do candidato. Retorna (score, detalhes:str)."""
    titulo_sp = faixa["titulo"]
    titulo_sp_norm = normalizar(titulo_sp)
    nucleo, versoes = separar_titulo(titulo_sp)
    nucleo_norm = normalizar(nucleo)
    artistas_norm = [normalizar(a) for a in faixa.get("artistas") or [] if normalizar(a)]

    titulo_c = cand.get("titulo") or ""
    titulo_c_norm = normalizar(titulo_c)
    canal_norm = normalizar(re.sub(r"\s*-\s*topic$", "", cand.get("canal") or "", flags=re.I))
    canal_norm = re.sub(r"\s*(vevo|official|oficial)$", "", canal_norm).strip()
    artistas_cand_norm = [normalizar(a) for a in cand.get("artistas") or []]

    # --- título
    cand_tem_extended = eh_extended(titulo_c)
    remover_ext = prefere_extended and cand_tem_extended and not eh_extended(titulo_sp)
    limpo = _limpar_titulo_candidato(titulo_c, artistas_norm + artistas_cand_norm, remover_extended=remover_ext)
    if nucleo_norm and limpo:
        ordenado_a = " ".join(sorted(nucleo_norm.split()))
        ordenado_b = " ".join(sorted(limpo.split()))
        nota_titulo = 0.5 * _token_set(nucleo_norm, limpo) + 0.5 * _ratio(ordenado_a, ordenado_b)
    else:
        nota_titulo = 0.0
    if len(nucleo_norm) >= 8 and _contem(titulo_c_norm, nucleo_norm):
        nota_titulo = max(nota_titulo, 0.85)

    # --- artista
    contexto = f"{titulo_c_norm} {canal_norm} {' '.join(artistas_cand_norm)}"
    nota_artista = 0.0
    for i, art in enumerate(artistas_norm):
        peso = 1.0 if i == 0 else 0.75
        if _contem(contexto, art) or art in artistas_cand_norm or (canal_norm and canal_norm == art):
            nota = 1.0
        else:
            nota = max(_partial(art, titulo_c_norm), _ratio(art, canal_norm) if canal_norm else 0,
                       max((_ratio(art, a) for a in artistas_cand_norm), default=0))
            nota = nota if nota >= 0.8 else nota * 0.5
        nota_artista = max(nota_artista, nota * peso)
    if not artistas_norm:
        nota_artista = 0.5

    # --- duração
    nota_dur, pen_dur = _nota_duracao(faixa.get("duracao"), cand.get("duracao"), prefere_extended, cand_tem_extended)

    if nota_dur is None:
        score = (nota_titulo * 40 + nota_artista * 30) / 70 * 100
    else:
        score = nota_titulo * 40 + nota_artista * 30 + nota_dur * 30
    score -= pen_dur
    motivos = []

    # --- versão exigida (remix de fulano, live, acoustic...)
    exigidos = termos_versao_exigidos(versoes)
    if exigidos:
        faltando = [t for t in exigidos if not _contem(titulo_c_norm, t)]
        if faltando:
            pen = 12 * len(faltando)
            if any(VERSAO_EXIGIDA.fullmatch(t) for t in faltando):
                pen += 20  # faltou o próprio tipo de versão (remix, live, acoustic...)
            pen = min(40, pen)
            score -= pen
            motivos.append(f"versão sem '{' '.join(faltando)}'")

    # --- penalidades por palavras indesejadas
    for palavra, pen in PENALIDADES.items():
        if _contem(titulo_c_norm, palavra) and not _contem(titulo_sp_norm, palavra):
            if palavra == "remix" and exigidos:
                continue
            score -= pen
            motivos.append(palavra)

    # --- bônus
    canal_bruto = (cand.get("canal") or "").lower()
    if cand.get("fonte") == "ytmusic" and cand.get("tipo") == "song":
        score += 8
    elif canal_bruto.endswith("- topic"):
        score += 8
    elif "vevo" in canal_bruto or "official audio" in titulo_c.lower():
        score += 4
    if prefere_extended and cand_tem_extended and not eh_extended(titulo_sp):
        score += 10
    if prefere_radio and "radio edit" in titulo_c_norm and "radio edit" not in titulo_sp_norm:
        score += 6

    score = max(0.0, min(100.0, score))
    detalhes = f"título {nota_titulo:.2f} | artista {nota_artista:.2f} | duração " + \
               (f"{nota_dur:.2f}" if nota_dur is not None else "n/d")
    if motivos:
        detalhes += " | penalidades: " + ", ".join(motivos)
    return round(score, 1), detalhes
