import os
import re
import shutil


def sanitizar_nome(nome):
    nome = re.sub(r'[\\/*?:"<>|]', "", nome or "")
    nome = re.sub(r"\s+", " ", nome).strip().rstrip(".")
    return nome[:150] or "Sem_Nome"


def tem_espaco_em_disco(caminho, limite_minimo_mb=500):
    try:
        _, _, livre = shutil.disk_usage(caminho)
        return (livre / (1024 * 1024)) >= limite_minimo_mb
    except Exception:
        return True


def formatar_tempo(segundos):
    if segundos is None:
        return "N/A"
    segundos = int(segundos)
    return f"{segundos // 60}:{segundos % 60:02d}"


def arquivos_legados(pasta):
    """Nomes normalizados dos MP3 existentes (snapshot para pastas baixadas pela versão antiga)."""
    if not os.path.isdir(pasta):
        return []
    return [re.sub(r"[^a-z0-9]", "", arq.lower()) for arq in os.listdir(pasta) if arq.lower().endswith(".mp3")]


def musica_ja_existe_legado(nomes_legados, titulo_musica):
    """Checagem antiga (por substring do título) usada para pastas sem manifesto."""
    if not nomes_legados or not titulo_musica:
        return False
    titulo_limpo = re.sub(r"[^a-z0-9]", "", titulo_musica.lower())
    if len(titulo_limpo) < 4:
        return False
    return any(titulo_limpo in arq for arq in nomes_legados)
