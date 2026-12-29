import os
import queue
import shutil
import threading

import customtkinter as ctk

from musicdl import config as cfg
from musicdl import validador_ia
from musicdl.downloader import Motor
from musicdl.spotify import SpotifyAuth
from musicdl.ui_biblioteca import BibliotecaFrame
from musicdl.util import tem_espaco_em_disco

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

AJUDA_LINKS = ("Cole seus links abaixo (1 por linha): playlist/álbum/faixa do Spotify, playlist ou vídeo do YouTube.\n"
               "Playlist com +100 músicas sem login: no app do Spotify abra a playlist, Ctrl+A, Ctrl+C e cole aqui "
               "(use uma linha '# Nome da Pasta' antes).")


class DownloaderApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Universal Music Downloader (Spotify & YouTube)")
        self.geometry("1000x820")
        self.minsize(860, 680)

        self.config_app = cfg.carregar()
        os.makedirs(self.config_app["diretorio_base"], exist_ok=True)
        self.auth = SpotifyAuth(self.config_app, cfg.salvar)
        self.motor = None
        self._fila_log = queue.Queue()

        self.tabs = ctk.CTkTabview(self, command=self._ao_trocar_aba)
        self.tabs.pack(fill="both", expand=True, padx=12, pady=(4, 12))
        self.aba_download = self.tabs.add("⬇ Download")
        self.aba_biblioteca = self.tabs.add("📚 Biblioteca")
        self.aba_config = self.tabs.add("⚙ Configurações")

        self._criar_aba_download()
        self.biblioteca = BibliotecaFrame(self.aba_biblioteca, lambda: self.config_app["diretorio_base"])
        self.biblioteca.pack(fill="both", expand=True)
        self._criar_aba_config()
        self.after(100, self._drenar_log)

    # ----------------------------------------------------------------- utilidades
    def log(self, mensagem):
        """Seguro para chamar de qualquer thread."""
        self._fila_log.put(mensagem)

    def _drenar_log(self):
        linhas = []
        try:
            while len(linhas) < 500:
                linhas.append(self._fila_log.get_nowait())
        except queue.Empty:
            pass
        if linhas:
            self.log_textbox.configure(state="normal")
            self.log_textbox.insert("end", "\n".join(linhas) + "\n")
            self.log_textbox.see("end")
            self.log_textbox.configure(state="disabled")
        self.after(100, self._drenar_log)

    def atualizar_progresso_ui(self, valor, texto):
        self.after(0, lambda: (self.progress_bar.set(valor), self.lbl_status_progresso.configure(text=texto)))

    def _ao_trocar_aba(self):
        if self.tabs.get() == "📚 Biblioteca":
            self.biblioteca.atualizar()

    # ------------------------------------------------------------- aba download
    def _criar_aba_download(self):
        aba = self.aba_download
        ctk.CTkLabel(aba, text="🎵 Music Downloader MP3", font=ctk.CTkFont(size=22, weight="bold")).pack(pady=(4, 4))

        frame_dir = ctk.CTkFrame(aba)
        frame_dir.pack(fill="x", padx=8, pady=4)
        self.lbl_pasta = ctk.CTkLabel(frame_dir, text=f"Pasta: {self.config_app['diretorio_base']}", anchor="w")
        self.lbl_pasta.pack(side="left", padx=10, fill="x", expand=True)
        ctk.CTkButton(frame_dir, text="Alterar Pasta", width=110, command=self.selecionar_pasta).pack(
            side="right", padx=10, pady=6)

        ctk.CTkLabel(aba, text=AJUDA_LINKS, anchor="w", justify="left", text_color="gray70").pack(
            fill="x", padx=8, pady=(8, 2))
        self.txt_links = ctk.CTkTextbox(aba, height=110)
        self.txt_links.pack(fill="x", padx=8, pady=4)

        op = ctk.CTkFrame(aba)
        op.pack(fill="x", padx=8, pady=4)
        self.chk_extended = ctk.CTkCheckBox(op, text="Priorizar 'extended'")
        self.chk_extended.select()
        self.chk_extended.pack(side="left", padx=10, pady=8)
        self.chk_radio_edit = ctk.CTkCheckBox(op, text="Priorizar 'radio edit'")
        self.chk_radio_edit.pack(side="left", padx=10, pady=8)
        self.chk_ia = ctk.CTkCheckBox(op, text="🤖 Validar com IA local", command=self._sincronizar_ia)
        if self.config_app.get("ia_ativa"):
            self.chk_ia.select()
        self.chk_ia.pack(side="left", padx=10, pady=8)

        ctk.CTkLabel(op, text="Duração Máx:").pack(side="left", padx=(10, 2))
        self.combo_duracao = ctk.CTkComboBox(op, values=["10 min", "13 min", "15 min", "20 min", "Sem Limite"], width=105)
        self.combo_duracao.set("15 min")
        self.combo_duracao.pack(side="left", padx=5)
        ctk.CTkLabel(op, text="Paralelos:").pack(side="left", padx=(10, 2))
        self.combo_threads = ctk.CTkComboBox(op, values=["1", "2", "3", "4", "6"], width=65)
        self.combo_threads.set("3")
        self.combo_threads.pack(side="left", padx=5)

        prog = ctk.CTkFrame(aba)
        prog.pack(fill="x", padx=8, pady=(8, 4))
        self.lbl_status_progresso = ctk.CTkLabel(prog, text="Aguardando início...", anchor="w")
        self.lbl_status_progresso.pack(fill="x", padx=10, pady=(5, 2))
        self.progress_bar = ctk.CTkProgressBar(prog)
        self.progress_bar.set(0)
        self.progress_bar.pack(fill="x", padx=10, pady=(0, 8))

        botoes = ctk.CTkFrame(aba, fg_color="transparent")
        botoes.pack(fill="x", padx=8, pady=6)
        self.btn_iniciar = ctk.CTkButton(botoes, text="▶ Iniciar Downloads", height=38,
                                         font=ctk.CTkFont(size=15, weight="bold"), command=self.iniciar_processamento)
        self.btn_iniciar.pack(side="left", fill="x", expand=True)
        self.btn_cancelar = ctk.CTkButton(botoes, text="⏹ Cancelar", height=38, width=120, state="disabled",
                                          fg_color="#8e2424", hover_color="#5e1717", command=self.cancelar)
        self.btn_cancelar.pack(side="right", padx=(8, 0))

        ctk.CTkLabel(aba, text="Console de Execução:", anchor="w").pack(fill="x", padx=8, pady=(4, 0))
        self.log_textbox = ctk.CTkTextbox(aba, height=170, state="disabled")
        self.log_textbox.pack(fill="both", expand=True, padx=8, pady=(4, 8))

    def selecionar_pasta(self):
        escolhida = ctk.filedialog.askdirectory(initialdir=self.config_app["diretorio_base"])
        if escolhida:
            self.config_app["diretorio_base"] = escolhida
            cfg.salvar(self.config_app)
            self.lbl_pasta.configure(text=f"Pasta: {escolhida}")

    def obter_limite_segundos(self):
        sel = self.combo_duracao.get()
        for minutos in (10, 13, 15, 20):
            if str(minutos) in sel:
                return minutos * 60
        return None

    def iniciar_processamento(self):
        texto = self.txt_links.get("1.0", "end").strip()
        if not texto:
            self.log("⚠️ Nenhum link informado.")
            return
        if not shutil.which("ffmpeg"):
            self.log("❌ FFmpeg não encontrado no sistema! Execute 'winget install FFmpeg' no terminal.")
            return
        if not tem_espaco_em_disco(self.config_app["diretorio_base"], 500):
            self.log("❌ Espaço em disco insuficiente! É necessário pelo menos 500 MB livres.")
            return

        opcoes = {
            "num_threads": int(self.combo_threads.get() or 2),
            "usar_extended": bool(self.chk_extended.get()),
            "usar_radio_edit": bool(self.chk_radio_edit.get()),
            "limite_segundos": self.obter_limite_segundos(),
            "ia_ativa": bool(self.chk_ia.get()),
        }
        self.btn_iniciar.configure(state="disabled", text="Baixando...")
        self.btn_cancelar.configure(state="normal")
        self.atualizar_progresso_ui(0.0, "Iniciando fila...")
        self.motor = Motor(self.config_app, self.auth, self.log, self.atualizar_progresso_ui)
        threading.Thread(target=self._rodar, args=(texto, opcoes), daemon=True).start()

    def _rodar(self, texto, opcoes):
        try:
            self.motor.executar(texto, opcoes)
        except Exception as e:
            self.log(f"❌ Erro inesperado: {e}")
        finally:
            self.after(0, self._fim_processamento)

    def _fim_processamento(self):
        self.btn_iniciar.configure(state="normal", text="▶ Iniciar Downloads")
        self.btn_cancelar.configure(state="disabled")

    def cancelar(self):
        if self.motor:
            self.motor.parar.set()
            self.btn_cancelar.configure(state="disabled")
            self.log("⏹️ Cancelando... (aguardando downloads em andamento)")

    # ------------------------------------------------------------- aba config
    def _criar_aba_config(self):
        aba = ctk.CTkScrollableFrame(self.aba_config, fg_color="transparent")
        aba.pack(fill="both", expand=True)
        titulo = ctk.CTkFont(size=16, weight="bold")

        # Spotify
        sp = ctk.CTkFrame(aba)
        sp.pack(fill="x", padx=6, pady=6)
        ctk.CTkLabel(sp, text="Spotify — playlists completas (sem limite de 100)", font=titulo, anchor="w").pack(
            fill="x", padx=10, pady=(8, 2))
        ctk.CTkLabel(sp, justify="left", anchor="w", text_color="gray70", text=(
            "1. Acesse developer.spotify.com/dashboard e crie um app (Web API).\n"
            f"2. Em Redirect URIs adicione exatamente: {self.auth.redirect_uri}\n"
            "3. Copie o Client ID, cole abaixo e clique em 'Entrar no Spotify'.\n"
            "Obs.: o Spotify só libera a lista completa de playlists suas ou colaborativas. Para playlists de terceiros, "
            "use Ctrl+A / Ctrl+C no app do Spotify e cole os links.")).pack(fill="x", padx=10)
        linha = ctk.CTkFrame(sp, fg_color="transparent")
        linha.pack(fill="x", padx=10, pady=8)
        ctk.CTkLabel(linha, text="Client ID:").pack(side="left")
        self.ent_client_id = ctk.CTkEntry(linha, width=320)
        self.ent_client_id.insert(0, self.config_app.get("spotify_client_id", ""))
        self.ent_client_id.pack(side="left", padx=6)
        self.btn_login = ctk.CTkButton(linha, text="Entrar no Spotify", command=self._login_spotify)
        self.btn_login.pack(side="left", padx=4)
        ctk.CTkButton(linha, text="Sair", width=60, fg_color="gray30", command=self._logout_spotify).pack(
            side="left", padx=4)
        self.lbl_spotify = ctk.CTkLabel(sp, text="", anchor="w")
        self.lbl_spotify.pack(fill="x", padx=10, pady=(0, 8))
        self._atualizar_status_spotify()

        # Validação
        va = ctk.CTkFrame(aba)
        va.pack(fill="x", padx=6, pady=6)
        ctk.CTkLabel(va, text="Validação das músicas", font=titulo, anchor="w").pack(fill="x", padx=10, pady=(8, 2))
        ctk.CTkLabel(va, justify="left", anchor="w", text_color="gray70", text=(
            "Cada resultado do YouTube recebe um score (0-100) comparando título, artista e duração com o Spotify,\n"
            "com penalidade para live, cover, karaokê, slowed, nightcore, remix não pedido etc.")).pack(fill="x", padx=10)
        self.sld_ok = self._slider(va, "Score para considerar OK:", "limiar_ok", 50, 95)
        self.sld_min = self._slider(va, "Score mínimo para baixar (abaixo disso é rejeitada; entre os dois = aviso):",
                                    "limiar_minimo", 20, 80)

        # IA
        ia = ctk.CTkFrame(aba)
        ia.pack(fill="x", padx=6, pady=6)
        ctk.CTkLabel(ia, text="IA local (Ollama) — opcional", font=titulo, anchor="w").pack(fill="x", padx=10, pady=(8, 2))
        ctk.CTkLabel(ia, justify="left", anchor="w", text_color="gray70", text=(
            "Usada só nos casos duvidosos: o modelo escolhe qual vídeo é a mesma música (ou nenhum).\n"
            "Instale em ollama.com e rode no terminal:  ollama pull qwen2.5:3b")).pack(fill="x", padx=10)
        linha_ia = ctk.CTkFrame(ia, fg_color="transparent")
        linha_ia.pack(fill="x", padx=10, pady=8)
        self.sw_ia = ctk.CTkSwitch(linha_ia, text="Ativar", command=self._sincronizar_ia_switch)
        if self.config_app.get("ia_ativa"):
            self.sw_ia.select()
        self.sw_ia.pack(side="left", padx=(0, 10))
        ctk.CTkLabel(linha_ia, text="URL:").pack(side="left")
        self.ent_ia_url = ctk.CTkEntry(linha_ia, width=200)
        self.ent_ia_url.insert(0, self.config_app.get("ia_url"))
        self.ent_ia_url.pack(side="left", padx=6)
        ctk.CTkLabel(linha_ia, text="Modelo:").pack(side="left")
        self.combo_modelo = ctk.CTkComboBox(linha_ia, values=[self.config_app.get("ia_modelo")], width=180)
        self.combo_modelo.set(self.config_app.get("ia_modelo"))
        self.combo_modelo.pack(side="left", padx=6)
        ctk.CTkButton(linha_ia, text="Testar conexão", command=self._testar_ia).pack(side="left", padx=4)
        self.lbl_ia = ctk.CTkLabel(ia, text="", anchor="w")
        self.lbl_ia.pack(fill="x", padx=10, pady=(0, 8))

        ctk.CTkButton(aba, text="💾 Salvar configurações", command=self._salvar_config).pack(pady=10)

    def _slider(self, master, rotulo, chave, minimo, maximo):
        linha = ctk.CTkFrame(master, fg_color="transparent")
        linha.pack(fill="x", padx=10, pady=4)
        lbl_valor = ctk.CTkLabel(linha, text=str(int(self.config_app[chave])), width=36)
        ctk.CTkLabel(linha, text=rotulo, anchor="w").pack(side="left")
        sld = ctk.CTkSlider(linha, from_=minimo, to=maximo, number_of_steps=maximo - minimo, width=220,
                            command=lambda v: lbl_valor.configure(text=str(int(v))))
        sld.set(self.config_app[chave])
        lbl_valor.pack(side="right")
        sld.pack(side="right", padx=6)
        return sld

    def _salvar_config(self, silencioso=False):
        c = self.config_app
        c["spotify_client_id"] = self.ent_client_id.get().strip()
        c["limiar_ok"] = int(self.sld_ok.get())
        c["limiar_minimo"] = min(int(self.sld_min.get()), c["limiar_ok"])
        c["ia_ativa"] = bool(self.sw_ia.get())
        c["ia_url"] = self.ent_ia_url.get().strip() or cfg.PADRAO["ia_url"]
        c["ia_modelo"] = self.combo_modelo.get().strip() or cfg.PADRAO["ia_modelo"]
        cfg.salvar(c)
        if not silencioso:
            self.log("💾 Configurações salvas.")
            self.lbl_ia.configure(text="Configurações salvas ✔")

    def _sincronizar_ia(self):
        (self.sw_ia.select if self.chk_ia.get() else self.sw_ia.deselect)()
        self._salvar_config(silencioso=True)

    def _sincronizar_ia_switch(self):
        (self.chk_ia.select if self.sw_ia.get() else self.chk_ia.deselect)()

    def _testar_ia(self):
        url = self.ent_ia_url.get().strip()
        self.lbl_ia.configure(text="Testando...")

        def tarefa():
            try:
                modelos = validador_ia.testar_conexao(url)
                def ok():
                    if modelos:
                        self.combo_modelo.configure(values=modelos)
                        if self.combo_modelo.get() not in modelos:
                            self.combo_modelo.set(modelos[0])
                    self.lbl_ia.configure(text=f"✅ Ollama conectado. Modelos: {', '.join(modelos) or 'nenhum (rode ollama pull)'}")
                self.after(0, ok)
            except Exception as e:
                self.after(0, lambda: self.lbl_ia.configure(text=f"❌ Não conectou ao Ollama: {e}"))
        threading.Thread(target=tarefa, daemon=True).start()

    def _atualizar_status_spotify(self, usuario=None):
        if self.auth.logado():
            self.lbl_spotify.configure(text=f"✅ Conectado{(' como ' + usuario) if usuario else ''} — playlists sem limite.")
        else:
            self.lbl_spotify.configure(text="⚪ Não conectado — playlists limitadas às primeiras 100 músicas.")

    def _login_spotify(self):
        self._salvar_config(silencioso=True)
        self.btn_login.configure(state="disabled", text="Aguardando navegador...")

        def tarefa():
            try:
                self.auth.login()
                usuario = self.auth.usuario()
                self.after(0, lambda: self._atualizar_status_spotify(usuario))
                self.log(f"✅ Login no Spotify realizado{(' como ' + usuario) if usuario else ''}.")
            except Exception as e:
                msg = str(e)
                self.after(0, lambda: self.lbl_spotify.configure(text=f"❌ {msg}"))
            finally:
                self.after(0, lambda: self.btn_login.configure(state="normal", text="Entrar no Spotify"))
        threading.Thread(target=tarefa, daemon=True).start()

    def _logout_spotify(self):
        self.auth.sair()
        self._atualizar_status_spotify()


if __name__ == "__main__":
    app = DownloaderApp()
    app.mainloop()
