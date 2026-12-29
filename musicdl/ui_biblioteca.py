"""Aba "Biblioteca": músicas baixadas por playlist, com capa, status de validação e ações."""
import os
import threading
import webbrowser
from tkinter import messagebox

import customtkinter as ctk

from . import biblioteca
from .util import formatar_tempo

try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None

POR_PAGINA = 40
TAM_ICONE = 56

STATUS_VISUAL = {
    "ok": ("✅ OK", "#2e7d32"),
    "ok_ia": ("🤖 OK (IA)", "#1565c0"),
    "ok_manual": ("👍 Conferida", "#2e7d32"),
    "aviso": ("⚠️ Aviso", "#c77700"),
    "sem_validacao": ("— Sem validação", "gray35"),
}
FILTROS = ["Todas", "⚠️ Avisos", "✅ OK", "Sem validação"]


def _placeholder():
    if Image is None:
        return None
    img = Image.new("RGB", (TAM_ICONE * 2, TAM_ICONE * 2), "#2b2b2b")
    d = ImageDraw.Draw(img)
    d.ellipse((38, 60, 62, 84), fill="#666666")
    d.rectangle((58, 24, 64, 72), fill="#666666")
    d.polygon([(64, 24), (88, 34), (88, 44), (64, 34)], fill="#666666")
    return ctk.CTkImage(light_image=img, dark_image=img, size=(TAM_ICONE, TAM_ICONE))


class BibliotecaFrame(ctk.CTkFrame):
    def __init__(self, master, obter_base):
        super().__init__(master, fg_color="transparent")
        self.obter_base = obter_base
        self.playlists = []
        self.pasta_atual = None
        self.faixas = []
        self.filtradas = []
        self.pagina = 0
        self._geracao = 0
        self._imagens = []  # mantém referências vivas
        self._img_placeholder = None
        self._montar()

    # ------------------------------------------------------------------ layout
    def _montar(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        esquerda = ctk.CTkFrame(self, width=240)
        esquerda.grid(row=0, column=0, sticky="nsw", padx=(0, 8))
        esquerda.grid_propagate(False)
        esquerda.grid_rowconfigure(1, weight=1)
        esquerda.grid_columnconfigure(0, weight=1)
        topo_esq = ctk.CTkFrame(esquerda, fg_color="transparent")
        topo_esq.grid(row=0, column=0, sticky="ew", padx=6, pady=6)
        ctk.CTkLabel(topo_esq, text="Playlists", font=ctk.CTkFont(size=15, weight="bold")).pack(side="left")
        ctk.CTkButton(topo_esq, text="⟳", width=32, command=self.atualizar).pack(side="right")
        self.lista_playlists = ctk.CTkScrollableFrame(esquerda, fg_color="transparent")
        self.lista_playlists.grid(row=1, column=0, sticky="nsew", padx=2, pady=(0, 6))

        direita = ctk.CTkFrame(self, fg_color="transparent")
        direita.grid(row=0, column=1, sticky="nsew")
        direita.grid_columnconfigure(0, weight=1)
        direita.grid_rowconfigure(2, weight=1)

        cab = ctk.CTkFrame(direita, fg_color="transparent")
        cab.grid(row=0, column=0, sticky="ew")
        self.lbl_playlist = ctk.CTkLabel(cab, text="Selecione uma playlist", anchor="w",
                                         font=ctk.CTkFont(size=17, weight="bold"))
        self.lbl_playlist.pack(side="left", fill="x", expand=True)
        self.btn_pasta = ctk.CTkButton(cab, text="📁 Abrir pasta", width=110, state="disabled",
                                       command=lambda: self.pasta_atual and os.startfile(self.pasta_atual))
        self.btn_pasta.pack(side="right")

        filtros = ctk.CTkFrame(direita, fg_color="transparent")
        filtros.grid(row=1, column=0, sticky="ew", pady=6)
        self.seg_filtro = ctk.CTkSegmentedButton(filtros, values=FILTROS, command=lambda _: self._aplicar_filtro())
        self.seg_filtro.set("Todas")
        self.seg_filtro.pack(side="left")
        self.txt_busca = ctk.CTkEntry(filtros, placeholder_text="🔎 Buscar...", width=200)
        self.txt_busca.pack(side="right")
        self.txt_busca.bind("<KeyRelease>", lambda _: self._aplicar_filtro())

        self.lista_faixas = ctk.CTkScrollableFrame(direita)
        self.lista_faixas.grid(row=2, column=0, sticky="nsew")
        self.lista_faixas.grid_columnconfigure(0, weight=1)

        rodape = ctk.CTkFrame(direita, fg_color="transparent")
        rodape.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        self.btn_ant = ctk.CTkButton(rodape, text="◀ Anterior", width=100, command=lambda: self._mudar_pagina(-1))
        self.btn_ant.pack(side="left")
        self.lbl_pagina = ctk.CTkLabel(rodape, text="")
        self.lbl_pagina.pack(side="left", expand=True)
        self.btn_prox = ctk.CTkButton(rodape, text="Próxima ▶", width=100, command=lambda: self._mudar_pagina(1))
        self.btn_prox.pack(side="right")

    # ---------------------------------------------------------------- playlists
    def atualizar(self):
        if self._img_placeholder is None:
            self._img_placeholder = _placeholder()
        self.playlists = biblioteca.listar_playlists(self.obter_base())
        for w in self.lista_playlists.winfo_children():
            w.destroy()
        if not self.playlists:
            ctk.CTkLabel(self.lista_playlists, text="Nenhuma música baixada\nainda nesta pasta.",
                         text_color="gray60").pack(pady=20)
        for p in self.playlists:
            texto = f"{p['nome']}\n{p['total']} músicas" + (f"  •  ⚠️ {p['avisos']}" if p["avisos"] else "")
            selecionada = self.pasta_atual and os.path.normcase(p["pasta"]) == os.path.normcase(self.pasta_atual)
            ctk.CTkButton(self.lista_playlists, text=texto, anchor="w", height=44,
                          fg_color=("#3a7ebf" if selecionada else "transparent"), border_width=1,
                          border_color="gray30", hover_color="gray25",
                          command=lambda pasta=p["pasta"], nome=p["nome"]: self.abrir_playlist(pasta, nome)
                          ).pack(fill="x", pady=2, padx=2)
        if self.pasta_atual and os.path.isdir(self.pasta_atual):
            self.abrir_playlist(self.pasta_atual, os.path.basename(self.pasta_atual), manter_pagina=True,
                                redesenhar_lista=False)

    def abrir_playlist(self, pasta, nome, manter_pagina=False, redesenhar_lista=True):
        trocou = self.pasta_atual != pasta
        self.pasta_atual = pasta
        self.faixas = biblioteca.listar_faixas(pasta)
        avisos = sum(1 for f in self.faixas if f.get("status") == "aviso")
        self.lbl_playlist.configure(text=f"{nome}  ({len(self.faixas)} músicas"
                                         + (f", ⚠️ {avisos} com aviso)" if avisos else ")"))
        self.btn_pasta.configure(state="normal")
        if trocou or not manter_pagina:
            self.pagina = 0
        if trocou and redesenhar_lista:
            self.atualizar_lista_lateral()
        self._aplicar_filtro(manter_pagina=manter_pagina and not trocou)

    def atualizar_lista_lateral(self):
        for btn in self.lista_playlists.winfo_children():
            if isinstance(btn, ctk.CTkButton):
                btn.configure(fg_color="transparent")
        for btn, p in zip([w for w in self.lista_playlists.winfo_children() if isinstance(w, ctk.CTkButton)],
                          self.playlists):
            if os.path.normcase(p["pasta"]) == os.path.normcase(self.pasta_atual or ""):
                btn.configure(fg_color="#3a7ebf")

    # ------------------------------------------------------------------ faixas
    def _aplicar_filtro(self, manter_pagina=False):
        filtro = self.seg_filtro.get()
        termo = self.txt_busca.get().strip().lower()
        res = []
        for f in self.faixas:
            st = f.get("status") or "sem_validacao"
            if filtro == "⚠️ Avisos" and st != "aviso":
                continue
            if filtro == "✅ OK" and st not in ("ok", "ok_ia", "ok_manual"):
                continue
            if filtro == "Sem validação" and st != "sem_validacao":
                continue
            if termo and termo not in " ".join(str(f.get(k) or "") for k in
                                               ("titulo", "artista", "yt_titulo", "arquivo")).lower():
                continue
            res.append(f)
        self.filtradas = res
        if not manter_pagina:
            self.pagina = 0
        self.pagina = min(self.pagina, max(0, (len(res) - 1) // POR_PAGINA))
        self._desenhar_pagina()

    def _mudar_pagina(self, delta):
        self.pagina += delta
        self._desenhar_pagina()

    def _desenhar_pagina(self):
        self._geracao += 1
        geracao = self._geracao
        for w in self.lista_faixas.winfo_children():
            w.destroy()
        self._imagens = []
        total_paginas = max(1, (len(self.filtradas) + POR_PAGINA - 1) // POR_PAGINA)
        self.lbl_pagina.configure(text=f"Página {self.pagina + 1} de {total_paginas}  •  {len(self.filtradas)} música(s)")
        self.btn_ant.configure(state="normal" if self.pagina > 0 else "disabled")
        self.btn_prox.configure(state="normal" if self.pagina < total_paginas - 1 else "disabled")
        try:
            self.lista_faixas._parent_canvas.yview_moveto(0)
        except Exception:
            pass

        if not self.filtradas:
            ctk.CTkLabel(self.lista_faixas, text="Nenhuma música para exibir.", text_color="gray60").grid(pady=30)
            return

        pagina = self.filtradas[self.pagina * POR_PAGINA:(self.pagina + 1) * POR_PAGINA]
        icones = []
        for i, faixa in enumerate(pagina):
            icones.append((self._linha(i, faixa), faixa["arquivo"]))

        pasta = self.pasta_atual
        threading.Thread(target=self._carregar_capas, args=(pasta, icones, geracao), daemon=True).start()

    def _linha(self, i, f):
        linha = ctk.CTkFrame(self.lista_faixas, fg_color=("gray86", "gray17"))
        linha.grid(row=i, column=0, sticky="ew", pady=3, padx=2)
        linha.grid_columnconfigure(1, weight=1)

        icone = ctk.CTkLabel(linha, text="", image=self._img_placeholder, width=TAM_ICONE, height=TAM_ICONE)
        icone.grid(row=0, column=0, rowspan=3, padx=8, pady=6)

        ctk.CTkLabel(linha, text=f.get("titulo") or f["arquivo"], anchor="w",
                     font=ctk.CTkFont(size=14, weight="bold")).grid(row=0, column=1, sticky="ew", pady=(6, 0))
        ctk.CTkLabel(linha, text=f.get("artista") or "", anchor="w", text_color="gray70"
                     ).grid(row=1, column=1, sticky="ew")

        info = []
        if f.get("yt_titulo"):
            info.append(f"YouTube: “{f['yt_titulo']}”" + (f" • {f['yt_canal']}" if f.get("yt_canal") else ""))
        dur = f.get("yt_duracao") or f.get("duracao_arquivo")
        if dur:
            txt = formatar_tempo(dur)
            if f.get("spotify_duracao"):
                txt += f" (Spotify {formatar_tempo(f['spotify_duracao'])})"
            info.append(txt)
        if f.get("score") is not None:
            info.append(f"score {f['score']}")
        if f.get("ia_motivo"):
            info.append(f["ia_motivo"])
        lbl_info = ctk.CTkLabel(linha, text="  •  ".join(info), anchor="w", text_color="gray55",
                                font=ctk.CTkFont(size=11), justify="left", wraplength=560)
        lbl_info.grid(row=2, column=1, sticky="ew", pady=(0, 6))

        st_txt, st_cor = STATUS_VISUAL.get(f.get("status") or "sem_validacao", STATUS_VISUAL["sem_validacao"])
        ctk.CTkLabel(linha, text=st_txt, text_color="white", fg_color=st_cor, corner_radius=6, width=110
                     ).grid(row=0, column=2, padx=8, pady=(6, 0), sticky="e")

        botoes = ctk.CTkFrame(linha, fg_color="transparent")
        botoes.grid(row=1, column=2, rowspan=2, padx=8, sticky="e")
        ctk.CTkButton(botoes, text="▶", width=32, command=lambda: os.startfile(f["caminho"])).pack(side="left", padx=1)
        if f.get("yt_url"):
            ctk.CTkButton(botoes, text="🔗", width=32, command=lambda: webbrowser.open(f["yt_url"])
                          ).pack(side="left", padx=1)
        if f.get("status") == "aviso":
            ctk.CTkButton(botoes, text="✔", width=32, fg_color="#2e7d32", hover_color="#1b5e20",
                          command=lambda: self._marcar_ok(f)).pack(side="left", padx=1)
        ctk.CTkButton(botoes, text="🗑", width=32, fg_color="#8e2424", hover_color="#5e1717",
                      command=lambda: self._excluir(f)).pack(side="left", padx=1)
        return icone

    def _carregar_capas(self, pasta, icones, geracao):
        if Image is None:
            return
        for label, arquivo in icones:
            if geracao != self._geracao:
                return
            caminho = biblioteca.obter_mini_capa(pasta, arquivo)
            if not caminho:
                continue
            try:
                img = Image.open(caminho)
                img.load()
            except Exception:
                continue
            self.after(0, self._definir_capa, label, img, geracao)

    def _definir_capa(self, label, img, geracao):
        if geracao != self._geracao:
            return
        try:
            ctk_img = ctk.CTkImage(light_image=img, dark_image=img, size=(TAM_ICONE, TAM_ICONE))
            self._imagens.append(ctk_img)
            label.configure(image=ctk_img)
        except Exception:
            pass

    # ------------------------------------------------------------------- ações
    def _marcar_ok(self, f):
        biblioteca.atualizar_faixa(self.pasta_atual, f["arquivo"], status="ok_manual")
        self.atualizar()

    def _excluir(self, f):
        if not messagebox.askyesno("Excluir música",
                                   f"Excluir o arquivo?\n\n{f['arquivo']}\n\n"
                                   "Ela será baixada novamente na próxima vez que a playlist for processada."):
            return
        biblioteca.remover_faixa(self.pasta_atual, f["arquivo"], apagar_arquivo=True)
        self.atualizar()
