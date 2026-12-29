"""Motor de download: lê links, busca no YouTube, valida e baixa."""
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadCancelled, match_filter_func

from . import biblioteca, matcher, spotify, validador_ia
from .util import arquivos_legados, formatar_tempo, musica_ja_existe_legado, sanitizar_nome, tem_espaco_em_disco

try:
    from ytmusicapi import YTMusic
except ImportError:
    YTMusic = None

SCORE_SUFICIENTE = 85  # para parar de buscar mais candidatos


class Motor:
    def __init__(self, config, auth, log, progresso):
        self.config = config
        self.auth = auth
        self.log = log
        self.progresso = progresso
        self.parar = threading.Event()
        self.abortar_por_disco = threading.Event()
        self._local = threading.local()
        self._lock = threading.Lock()
        self.nao_baixadas = []
        self.com_aviso = []
        self.baixadas = 0
        self._feitas = 0
        self._total = 0

    # ------------------------------------------------------------------ util
    def _registrar_nao_baixada(self, playlist, faixa, motivo):
        with self._lock:
            self.nao_baixadas.append(f"{playlist} > {faixa} (Motivo: {motivo})")

    def _avancar(self, texto):
        with self._lock:
            self._feitas += 1
            frac = self._feitas / self._total if self._total else 1.0
            feitas, total = self._feitas, self._total
        self.progresso(frac, f"{texto} — {feitas}/{total} ({int(frac * 100)}%)")

    def _ydl_busca(self):
        if not hasattr(self._local, "ydl_busca"):
            self._local.ydl_busca = YoutubeDL({
                "quiet": True, "no_warnings": True, "skip_download": True,
                "extract_flat": "in_playlist", "ignoreerrors": True, "no_color": True,
            })
        return self._local.ydl_busca

    def _ytmusic(self):
        if YTMusic is None:
            return None
        if not hasattr(self._local, "ytmusic"):
            try:
                self._local.ytmusic = YTMusic()
            except Exception:
                self._local.ytmusic = None
        return self._local.ytmusic

    def _hook(self, d):
        if self.parar.is_set():
            raise DownloadCancelled("Cancelado pelo usuário")

    def _checar_disco(self):
        if not tem_espaco_em_disco(self.config["diretorio_base"], 500):
            if not self.abortar_por_disco.is_set():
                self.log("\n⚠️ [DISCO CHEIO] Espaço abaixo de 500 MB! Abortando...")
            self.abortar_por_disco.set()
        return not self.abortar_por_disco.is_set()

    # ---------------------------------------------------------------- fila
    def executar(self, texto_links, opcoes):
        jobs = self._montar_jobs(texto_links)
        n = opcoes["num_threads"]
        lim = opcoes["limite_segundos"]
        self.log(f"\n🚀 Iniciando fila com {len(jobs)} item(ns) | Limite por faixa: "
                 f"{str(lim // 60) + ' min' if lim else 'Sem Limite'} | Paralelos: {n}")
        if opcoes.get("ia_ativa"):
            self.log(f"🤖 Validação por IA local ativa ({self.config.get('ia_modelo')})")
        if YTMusic is None:
            self.log("ℹ️ 'ytmusicapi' não instalado: busca no YouTube Music desativada (pip install ytmusicapi).")

        for job in jobs:
            if self.parar.is_set() or self.abortar_por_disco.is_set():
                break
            try:
                if job["tipo"] == "spotify_colecao":
                    self._job_spotify_colecao(job["url"], opcoes)
                elif job["tipo"] == "spotify_faixas":
                    self._job_spotify_faixas(job["nome"], job["urls"], opcoes)
                elif job["tipo"] == "youtube":
                    self._job_youtube(job["url"], job["playlist"], opcoes)
                else:
                    self.log(f"⚠️ Link não suportado: {job['url']}")
                    self._registrar_nao_baixada("Desconhecida", job["url"], "Link não suportado")
            except Exception as e:
                self.log(f"❌ Erro ao processar '{job.get('url') or job.get('nome')}': {e}")
                self._registrar_nao_baixada("Erro Link", job.get("url") or job.get("nome"), str(e))
        self._finalizar()

    def _montar_jobs(self, texto):
        """Linhas '# Nome' definem a pasta dos links de faixas do Spotify que vierem a seguir."""
        jobs = []
        grupos = {}
        nome_grupo = "Spotify_Faixas"
        for linha in texto.splitlines():
            linha = linha.strip()
            if not linha:
                continue
            if linha.startswith("#"):
                nome_grupo = sanitizar_nome(linha.lstrip("#").strip()) or "Spotify_Faixas"
                continue
            # Ctrl+C no Spotify desktop pode colar vários links separados por espaço
            for url in re.split(r"\s+", linha):
                tipo, _ = spotify.identificar_link(url)
                if tipo == "track":
                    if nome_grupo not in grupos:
                        grupos[nome_grupo] = {"tipo": "spotify_faixas", "nome": nome_grupo, "urls": []}
                        jobs.append(grupos[nome_grupo])
                    grupos[nome_grupo]["urls"].append(url)
                    continue
                if tipo in ("playlist", "album"):
                    jobs.append({"tipo": "spotify_colecao", "url": url})
                elif "youtube.com/playlist" in url or ("list=" in url and "watch?v=" not in url):
                    jobs.append({"tipo": "youtube", "url": url, "playlist": True})
                elif "youtube.com/watch" in url or "youtu.be/" in url or "music.youtube.com" in url:
                    jobs.append({"tipo": "youtube", "url": url, "playlist": False})
                else:
                    jobs.append({"tipo": "desconhecido", "url": url})
        return jobs

    # ------------------------------------------------------------- spotify
    def _job_spotify_colecao(self, url, opcoes):
        self.log(f"🔍 Lendo Spotify: {url}")
        dados = spotify.obter_colecao(url, self.auth, self.log)
        if dados["truncado"]:
            self.log(f"⚠️ A leitura pública do Spotify só retorna as primeiras {spotify.LIMITE_EMBED} músicas! "
                     "Para pegar a playlist inteira: faça login no Spotify (aba Configurações) "
                     "OU no app do Spotify selecione todas as faixas (Ctrl+A), copie (Ctrl+C) e cole aqui.")
        self._processar_faixas(dados["nome"], dados["faixas"], url, opcoes, dados["fonte"])

    def _job_spotify_faixas(self, nome, urls, opcoes):
        self.log(f"🔍 Lendo {len(urls)} faixa(s) do Spotify para '{nome}'...")
        ids = []
        for u in urls:
            _, id_ = spotify.identificar_link(u)
            if id_ and id_ not in ids:
                ids.append(id_)

        def ler(id_):
            for tentativa in range(3):
                try:
                    return spotify.obter_faixa_embed(id_)
                except Exception:
                    time.sleep(1 + tentativa)
            self._registrar_nao_baixada(nome, f"spotify:track:{id_}", "Falha ao ler dados da faixa")
            return None

        with ThreadPoolExecutor(max_workers=max(4, opcoes["num_threads"])) as ex:
            faixas = [f for f in ex.map(ler, ids) if f and f["titulo"]]
        self._processar_faixas(nome, faixas, None, opcoes, "links de faixas")

    def _processar_faixas(self, nome_playlist, faixas, origem, opcoes, fonte):
        pasta = os.path.join(self.config["diretorio_base"], nome_playlist)
        os.makedirs(pasta, exist_ok=True)
        self.log(f"📂 [Spotify] '{nome_playlist}' ({len(faixas)} músicas, via {fonte})")
        ja_baixados = biblioteca.spotify_ids_baixados(pasta)
        pasta_legada = [] if biblioteca.carregar_manifesto(pasta)["faixas"] else arquivos_legados(pasta)

        def executar_rodada(lista_faixas, workers, rotulo_prog, registrar_falha_stream):
            pendentes = []
            with self._lock:
                self._feitas, self._total = 0, len(lista_faixas)

            def tarefa(args):
                idx, faixa = args
                try:
                    res = self._processar_faixa(
                        faixa, idx, len(lista_faixas), pasta, nome_playlist, origem,
                        ja_baixados, pasta_legada, opcoes, registrar_falha_stream=registrar_falha_stream,
                    )
                    if res and res[0] == "falha_stream":
                        with self._lock:
                            pendentes.append(faixa)
                except DownloadCancelled:
                    pass
                except Exception as e:
                    self.log(f"  ❌ [{nome_playlist}] Erro inesperado em '{faixa['titulo']}': {e}")
                    self._registrar_nao_baixada(nome_playlist, faixa["titulo"], str(e))
                finally:
                    self._avancar(rotulo_prog)

            with ThreadPoolExecutor(max_workers=workers) as ex:
                list(ex.map(tarefa, enumerate(lista_faixas, 1)))
            return pendentes

        pendentes = executar_rodada(faixas, opcoes["num_threads"], f"Playlist '{nome_playlist}'",
                                    registrar_falha_stream=False)

        # Se houve erro "Falha ao baixar stream", repete automaticamente só as que falharam (até 2 rodadas extras)
        max_rodadas_retry = 2
        for rodada in range(1, max_rodadas_retry + 1):
            if not pendentes or self.parar.is_set() or self.abortar_por_disco.is_set():
                break
            self.log(f"\n🔄 [{nome_playlist}] {len(pendentes)} música(s) com falha ao baixar stream — "
                     f"aguardando 5s para nova tentativa automática ({rodada}/{max_rodadas_retry})...")
            for _ in range(10):
                if self.parar.is_set():
                    break
                time.sleep(0.5)
            if self.parar.is_set():
                break
            ja_baixados = biblioteca.spotify_ids_baixados(pasta)
            pendentes = executar_rodada(
                pendentes, 1, f"Retry {rodada}/{max_rodadas_retry} '{nome_playlist}'",
                registrar_falha_stream=(rodada == max_rodadas_retry),
            )

    def _nome_arquivo(self, faixa):
        artistas = ", ".join(faixa["artistas"][:3]) or "Desconhecido"
        return sanitizar_nome(f"{artistas} - {faixa['titulo']}") + ".mp3"

    def _processar_faixa(self, faixa, idx, total, pasta, nome_playlist, origem, ja_baixados, pasta_legada, opcoes,
                         registrar_falha_stream=True):
        rotulo = f"[{nome_playlist}] ({idx}/{total})"
        descricao = f"{faixa['titulo']} - {faixa['artista']}"
        if self.parar.is_set():
            return
        if not self._checar_disco():
            self._registrar_nao_baixada(nome_playlist, descricao, "Sem espaço em disco")
            return

        arquivo = self._nome_arquivo(faixa)
        if (faixa.get("id") and faixa["id"] in ja_baixados) or os.path.exists(os.path.join(pasta, arquivo)) or \
                (pasta_legada and musica_ja_existe_legado(pasta_legada, faixa["titulo"])):
            self.log(f"  ⏭️ {rotulo} Já existe: {descricao}")
            return

        candidatos = self._buscar_candidatos(faixa, opcoes)
        if not candidatos:
            self.log(f"  ⚠️ {rotulo} Nada encontrado no YouTube: {descricao}")
            self._registrar_nao_baixada(nome_playlist, descricao, "Nenhum resultado no YouTube")
            return

        escolhido, status, motivo_ia = self._decidir(faixa, candidatos, opcoes)
        if escolhido is None:
            melhor = candidatos[0]
            self.log(f"  🚫 {rotulo} Rejeitado (score {melhor['score']}): {descricao}  ≠  '{melhor['titulo']}'")
            self._registrar_nao_baixada(nome_playlist, descricao,
                                        f"Nenhum resultado confiável (melhor: '{melhor['titulo']}' score "
                                        f"{melhor['score']}{'; IA: ' + motivo_ia if motivo_ia else ''})")
            return

        icone = {"ok": "⬇️", "ok_ia": "🤖", "aviso": "⚠️"}[status]
        self.log(f"  {icone} {rotulo} [{formatar_tempo(escolhido.get('duracao'))}] score {escolhido['score']}: "
                 f"{descricao}  ←  '{escolhido['titulo']}'")

        caminho = os.path.join(pasta, arquivo)
        ok, erro_stream = self._baixar_audio(escolhido["url"], caminho)

        # Fallback: se o vídeo escolhido falhou no stream, tenta o 2º melhor candidato validado
        if not ok and not self.parar.is_set():
            lim_min = float(self.config.get("limiar_minimo", 50))
            lim_ok = float(self.config.get("limiar_ok", 72))
            alternativa = next((c for c in candidatos if c["id"] != escolhido["id"] and c["score"] >= lim_min), None)
            if alternativa:
                self.log(f"  🔁 {rotulo} Tentando alternativa (score {alternativa['score']}): '{alternativa['titulo']}'")
                ok, erro_stream = self._baixar_audio(alternativa["url"], caminho)
                if ok:
                    escolhido = alternativa
                    status = matcher.STATUS_OK if alternativa["score"] >= lim_ok else matcher.STATUS_AVISO

        if not ok:
            if registrar_falha_stream:
                motivo = f"Falha ao baixar stream: {erro_stream}" if erro_stream else "Falha ao baixar stream"
                self._registrar_nao_baixada(nome_playlist, descricao, motivo)
            return ("falha_stream", erro_stream)

        capa_url = faixa.get("capa_url") or spotify.obter_capa_oembed(faixa.get("id"))
        capa = biblioteca.baixar_imagem(capa_url) or \
            biblioteca.baixar_imagem(f"https://i.ytimg.com/vi/{escolhido['id']}/hqdefault.jpg")
        capa_grande, capa_mini = biblioteca.preparar_capa(capa)
        biblioteca.aplicar_tags(caminho, faixa["titulo"], faixa["artista"], faixa.get("album"),
                                capa_grande, f"score {escolhido['score']} | {status}", escolhido["url"])
        biblioteca.salvar_mini_capa(pasta, arquivo, capa_mini)
        biblioteca.registrar_faixa(pasta, arquivo, {
            "titulo": faixa["titulo"], "artista": faixa["artista"], "album": faixa.get("album"),
            "spotify_id": faixa.get("id"), "spotify_duracao": faixa.get("duracao"),
            "yt_id": escolhido["id"], "yt_url": escolhido["url"], "yt_titulo": escolhido["titulo"],
            "yt_canal": escolhido.get("canal"), "yt_duracao": escolhido.get("duracao"),
            "yt_fonte": escolhido.get("fonte"), "score": escolhido["score"], "status": status,
            "detalhes": escolhido.get("detalhes"), "ia_motivo": motivo_ia,
            "data": time.strftime("%Y-%m-%d %H:%M"),
        }, playlist=nome_playlist, origem=origem)

        with self._lock:
            self.baixadas += 1
            if status == matcher.STATUS_AVISO:
                self.com_aviso.append(f"{nome_playlist} > {descricao}  ←  '{escolhido['titulo']}' "
                                      f"(score {escolhido['score']})")

    # --------------------------------------------------- busca e validação
    def _buscar_candidatos(self, faixa, opcoes):
        ext, radio, limite = opcoes["usar_extended"], opcoes["usar_radio_edit"], opcoes["limite_segundos"]
        candidatos = {}

        def adicionar(cand):
            if not cand.get("id") or cand["id"] in candidatos:
                return
            if limite and cand.get("duracao") and cand["duracao"] > limite:
                return
            cand["score"], cand["detalhes"] = matcher.pontuar(faixa, cand, ext, radio)
            cand["extended"] = matcher.eh_extended(cand.get("titulo"))
            candidatos[cand["id"]] = cand

        def suficiente():
            if not candidatos:
                return False
            melhor = max(candidatos.values(), key=lambda c: c["score"])
            if ext and not melhor.get("extended"):
                return False
            return melhor["score"] >= SCORE_SUFICIENTE

        nucleo, _ = matcher.separar_titulo(faixa["titulo"])
        titulo_busca = re.sub(r"[\(\[]\s*(feat|ft|with)\.?[^\)\]]*[\)\]]", "", faixa["titulo"], flags=re.I)
        titulo_busca = re.sub(r"\s[-–]\s", " ", titulo_busca)
        artista_principal = faixa["artistas"][0] if faixa["artistas"] else ""
        base = re.sub(r"\s+", " ", f"{artista_principal} {titulo_busca}").strip()

        # 1) YouTube Music (resultados do tipo "song" = áudio oficial)
        ytm = self._ytmusic()
        if ytm is not None:
            buscas_ytm = []
            if ext:
                buscas_ytm.append(f"{titulo_busca} {artista_principal} extended")
            buscas_ytm.append(f"{titulo_busca} {faixa['artista']}")
            for q_ytm in buscas_ytm:
                if suficiente() or self.parar.is_set():
                    break
                try:
                    for r in ytm.search(q_ytm, filter="songs", limit=8)[:8]:
                        if not r.get("videoId"):
                            continue
                        artistas = [a.get("name", "") for a in r.get("artists") or []]
                        adicionar({
                            "id": r["videoId"], "url": f"https://www.youtube.com/watch?v={r['videoId']}",
                            "titulo": r.get("title") or "", "artistas": artistas, "canal": ", ".join(artistas),
                            "duracao": r.get("duration_seconds"), "fonte": "ytmusic", "tipo": "song",
                        })
                except Exception:
                    pass

        # 2) Busca normal no YouTube (cascata)
        consultas = []
        if ext:
            consultas += [f"{base} extended mix", f"{base} extended"]
        if radio:
            consultas.append(f"{base} radio edit")
        consultas += [f"{base} audio", base, f"{nucleo} {faixa['artista']}"]
        for consulta in consultas:
            if suficiente() or self.parar.is_set():
                break
            try:
                info = self._ydl_busca().extract_info(f"ytsearch8:{consulta}", download=False)
            except Exception:
                continue
            for e in (info or {}).get("entries") or []:
                if not e or not e.get("id"):
                    continue
                adicionar({
                    "id": e["id"], "url": e.get("url") if str(e.get("url", "")).startswith("http")
                    else f"https://www.youtube.com/watch?v={e['id']}",
                    "titulo": e.get("title") or "", "canal": e.get("channel") or e.get("uploader") or "",
                    "duracao": e.get("duration"), "fonte": "youtube",
                })
        lim_ok = float(self.config.get("limiar_ok", 72))
        return sorted(
            candidatos.values(),
            key=lambda c: (c["score"] + (10 if (ext and c.get("extended") and c["score"] >= lim_ok) else 0), c["score"]),
            reverse=True,
        )

    def _decidir(self, faixa, candidatos, opcoes):
        """Retorna (candidato|None, status, motivo_ia)."""
        lim_ok = float(self.config.get("limiar_ok", 72))
        lim_min = float(self.config.get("limiar_minimo", 50))
        melhor = candidatos[0]
        if melhor["score"] >= lim_ok:
            return melhor, matcher.STATUS_OK, None

        if opcoes.get("ia_ativa") and melhor["score"] >= 25:
            top = candidatos[:5]
            r = validador_ia.escolher_candidato(
                self.config["ia_url"], self.config["ia_modelo"], faixa, top,
                prefere_extended=opcoes["usar_extended"],
            )
            if r is not None:
                if r["indice"] >= 0 and r["confianca"] >= 60:
                    cand = top[r["indice"]]
                    status = matcher.STATUS_OK_IA if cand["score"] >= 35 else matcher.STATUS_AVISO
                    return cand, status, f"IA ({int(r['confianca'])}%): {r['motivo']}"
                if melhor["score"] >= lim_min:
                    return melhor, matcher.STATUS_AVISO, f"IA não confirmou: {r['motivo']}"
                return None, None, r["motivo"]

        if melhor["score"] >= lim_min:
            return melhor, matcher.STATUS_AVISO, None
        return None, None, None

    # ------------------------------------------------------------ download
    def _baixar_audio(self, url, caminho_mp3):
        base = os.path.splitext(caminho_mp3)[0]
        opts = {
            "format": "bestaudio/best",
            "outtmpl": base + ".%(ext)s",
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "no_color": True,
            "nocheckcertificate": True,
            "concurrent_fragment_downloads": 2,
            "retries": 3,
            "fragment_retries": 3,
            "progress_hooks": [self._hook],
            "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}],
        }
        ultimo_erro = ""
        for tentativa in range(3):
            try:
                with YoutubeDL(opts) as ydl:
                    ydl.download([url])
                if os.path.exists(caminho_mp3):
                    return True, ""
            except DownloadCancelled:
                raise
            except Exception as e:
                ultimo_erro = str(e).splitlines()[0][:150]
                if tentativa == 2:
                    self.log(f"    ❌ Falha no stream: {ultimo_erro}")
                else:
                    time.sleep(2 * (tentativa + 1))
        return os.path.exists(caminho_mp3), ultimo_erro

    # ------------------------------------------------------------- youtube
    def _job_youtube(self, url, eh_playlist, opcoes):
        if not self._checar_disco():
            self._registrar_nao_baixada("YouTube", url, "Sem espaço em disco")
            return
        if eh_playlist:
            self.log(f"🔍 Identificando Playlist YouTube: {url}")
            with YoutubeDL({"extract_flat": True, "skip_download": True, "quiet": True}) as ydl:
                info = ydl.extract_info(url, download=False)
            nome = sanitizar_nome((info or {}).get("title") or "YouTube_Playlist")
            total = len((info or {}).get("entries") or [])
        else:
            nome, total = "Musicas_Avulsas", 1
        pasta = os.path.join(self.config["diretorio_base"], nome)
        os.makedirs(pasta, exist_ok=True)
        self.log(f"📂 [YouTube] Baixando em '{nome}'...")
        with self._lock:
            self._feitas, self._total = 0, max(total, 1)

        def pos_download(caminho):
            arquivo = os.path.basename(caminho)
            if arquivo.lower().endswith(".mp3"):
                biblioteca.registrar_faixa(pasta, arquivo, {
                    "titulo": os.path.splitext(arquivo)[0], "artista": "", "status": matcher.STATUS_SEM_VALIDACAO,
                    "yt_url": url if not eh_playlist else None, "data": time.strftime("%Y-%m-%d %H:%M"),
                }, playlist=nome, origem=url)
                self.log(f"  ⬇️ [{nome}] {arquivo}")
                with self._lock:
                    self.baixadas += 1
                self._avancar(f"YouTube '{nome}'")

        opts = {
            "format": "bestaudio/best",
            "writethumbnail": True,
            "postprocessors": [
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"},
                {"key": "FFmpegThumbnailsConvertor", "format": "jpg"},
                {"key": "FFmpegMetadata", "add_metadata": True},
                {"key": "EmbedThumbnail", "already_have_thumbnail": False},
            ],
            "outtmpl": os.path.join(pasta, "%(title)s.%(ext)s"),
            "ignoreerrors": True,
            "nocheckcertificate": True,
            "quiet": True,
            "no_warnings": True,
            "no_color": True,
            "noplaylist": not eh_playlist,
            "concurrent_fragment_downloads": 4,
            "progress_hooks": [self._hook],
            "post_hooks": [pos_download],
            "download_archive": os.path.join(pasta, ".yt_archive.txt"),
        }
        if opcoes["limite_segundos"]:
            opts["match_filter"] = match_filter_func(f"duration <=? {opcoes['limite_segundos']}")
        try:
            with YoutubeDL(opts) as ydl:
                ydl.download([url])
        except DownloadCancelled:
            pass
        except Exception as e:
            self.log(f"❌ Erro ao baixar do YouTube: {e}")
            self._registrar_nao_baixada(nome, url, str(e))

    # ------------------------------------------------------------ relatório
    def _finalizar(self):
        if self.parar.is_set():
            self.log("\n⏹️ Downloads cancelados pelo usuário.")
            self.progresso(0.0, "Cancelado")
        elif self.abortar_por_disco.is_set():
            self.log("\n🛑 Download interrompido: Disco cheio!")
            self.progresso(0.0, "Interrompido (Disco Cheio)")
        else:
            self.log(f"\n✨ Processamento finalizado! {self.baixadas} música(s) baixada(s).")
            self.progresso(1.0, "Concluído (100%)")

        linhas = []
        if self.com_aviso:
            self.log(f"\n⚠️ {len(self.com_aviso)} música(s) baixada(s) COM AVISO (confira na aba Biblioteca):")
            for item in self.com_aviso:
                self.log(f"  • {item}")
            linhas += ["MÚSICAS BAIXADAS COM AVISO (conferir manualmente)", "=" * 70] + self.com_aviso + [""]
        if self.nao_baixadas:
            self.log("\n" + "=" * 70)
            self.log("📋 LISTA DE MÚSICAS NÃO BAIXADAS (Playlist > Música):")
            for item in self.nao_baixadas:
                self.log(f"  • {item}")
            self.log("=" * 70)
            linhas += ["MÚSICAS NÃO BAIXADAS", "Formato: [Playlist] > [Música] (Motivo)", "=" * 70] + self.nao_baixadas
        elif not self.parar.is_set():
            self.log("🎉 Todas as músicas foram baixadas ou já existiam!")

        if linhas:
            caminho = os.path.join(self.config["diretorio_base"], "musicas_nao_baixadas.txt")
            try:
                with open(caminho, "w", encoding="utf-8") as f:
                    f.write("RELATÓRIO DE DOWNLOAD - " + time.strftime("%Y-%m-%d %H:%M") + "\n\n")
                    f.write("\n".join(linhas) + "\n")
                self.log(f"📄 Relatório salvo em: {caminho}")
            except Exception as e:
                self.log(f"⚠️ Erro ao salvar relatório: {e}")
