# Music Downloader

Projeto focado em agilizar a vida de quem trabalha com música, principalmente DJs que montam playlists no Spotify e depois precisam fazer o corre de baixar tudo em MP3 para tocar.

Com uma interface simples, o app automatiza o processo de busca no YouTube, download, conversão para MP3, organização por playlist e controle de qualidade do resultado.

## Visão Geral

O objetivo é transformar este fluxo:

1. montar playlist no Spotify
2. pesquisar faixa por faixa
3. baixar manualmente
4. organizar arquivos

em um processo automatizado, com poucos cliques e muito menos tempo perdido.

## Principais Recursos

- Download de playlists do Spotify para MP3 (via busca inteligente no YouTube / YouTube Music)
- **Playlists com mais de 100 músicas** (login no Spotify ou colando os links das faixas)
- **Validação de cada música** com score (título + artista + duração) e penalidade para live, cover, karaokê, slowed, nightcore, remix não pedido etc.
- Músicas duvidosas são baixadas **com aviso**; as sem resultado confiável são rejeitadas
- **IA local opcional (Ollama)** para desempatar os casos duvidosos
- **Biblioteca** com capa, nome, artista e status de cada música, por playlist
- Download de playlists e links avulsos do YouTube
- Opção de priorizar versões Extended / Radio Edit para sets de DJ
- Limitador de duração por faixa (10, 13, 15, 20 min ou sem limite)
- Downloads paralelos para acelerar o processamento
- Organização automática por nome da playlist, arquivos nomeados como `Artista - Música.mp3`
- Tags ID3 (título/artista/álbum) e capa do álbum do Spotify embutidas no MP3
- Relatório de músicas não baixadas e baixadas com aviso
- Verificação de espaço em disco e botão de cancelar

## Para Quem Este Projeto Foi Feito

- DJs de pista, rádio ou eventos
- Produtores e curadores musicais
- Pessoas que montam playlists com frequência e precisam de ganho de tempo

## Tecnologias Utilizadas

- Python
- CustomTkinter (interface gráfica)
- yt-dlp (busca e download)
- FFmpeg (conversão para MP3 e metadados)
- Requests + BeautifulSoup (leitura dos dados públicos de playlists)

## Requisitos

- Windows 10 ou 11
- Python 3.10+
- FFmpeg instalado no sistema

Instalação de FFmpeg no Windows (PowerShell):

```powershell
winget install FFmpeg
```

## Instalação do Projeto

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Como Executar

```powershell
python app_download.py
```

## Como Usar

1. Abra o aplicativo.
2. Escolha a pasta de destino dos arquivos.
3. Cole os links (um por linha):
	- playlist do Spotify
	- playlist do YouTube
	- música avulsa do YouTube
4. Marque a opção Extended se quiser priorizar versões estendidas.
5. Defina o limite de duração por faixa.
6. Ajuste a quantidade de downloads paralelos.
7. Clique em Iniciar Downloads.
8. Confira o resultado na aba **Biblioteca** (filtro "⚠️ Avisos" mostra o que precisa de conferência).

## Playlists com mais de 100 músicas

A leitura pública do Spotify (sem login) só retorna as 100 primeiras faixas. Duas saídas:

**Opção A — colar os links (sem conta de desenvolvedor):**

1. No app do Spotify, abra a playlist, clique em uma música, `Ctrl+A` e `Ctrl+C`.
2. No downloader, escreva uma linha com o nome da pasta e cole os links embaixo:

```
# Meu Set House
https://open.spotify.com/track/...
https://open.spotify.com/track/...
```

**Opção B — login no Spotify (API oficial):**

1. Crie um app em https://developer.spotify.com/dashboard (Web API).
2. Em *Redirect URIs* adicione `http://127.0.0.1:8888/callback`.
3. Na aba **Configurações**, cole o Client ID e clique em *Entrar no Spotify*.

> Pelas regras atuais do Spotify, o modo desenvolvedor exige conta Premium e a API só lista as faixas de playlists suas ou colaborativas. Para playlists de terceiros use a opção A.

## Validação das músicas

Para cada faixa do Spotify o app junta candidatos do YouTube Music (resultados do tipo "música") e do YouTube e calcula um score de 0 a 100:

| Critério | Peso |
|---|---|
| Similaridade do título | 40 |
| Artista no título/canal | 30 |
| Diferença de duração vs. Spotify | 30 |
| Bônus: canal "- Topic", YouTube Music, VEVO | + |
| Penalidades: live, cover, karaokê, slowed, nightcore, 1 hora, remix/versão diferente... | − |

- score ≥ limiar OK (padrão 72) → baixada como ✅ OK
- entre o mínimo (padrão 50) e o OK → baixada com ⚠️ aviso
- abaixo do mínimo → não baixada (vai para o relatório com o melhor candidato encontrado)

Os limiares podem ser ajustados na aba Configurações. Na Biblioteca dá para ouvir, abrir o vídeo de origem, marcar como conferida ou excluir (a música excluída é baixada de novo na próxima execução).

### IA local (opcional)

1. Instale o [Ollama](https://ollama.com) e rode `ollama pull qwen2.5:3b` (ou outro modelo).
2. Na aba Configurações ative a IA, clique em *Testar conexão* e escolha o modelo.

A IA só é consultada quando o score fica abaixo do limiar OK: ela recebe a faixa do Spotify e os 5 melhores vídeos e diz qual é a mesma gravação (ou nenhum).

## Diferenciais de Performance

- Paralelismo para processar múltiplos links ao mesmo tempo
- Filtro por duração para evitar faixas longas fora do objetivo
- Estratégia de busca em cascata para aumentar chance de match correto
- Skip inteligente de arquivos já existentes

## Estrutura de Saída

- Cada playlist vai para uma pasta com o nome da própria playlist
- Faixas avulsas vão para a pasta Musicas_Avulsas
- Cada pasta tem um `.biblioteca.json` (dados de validação) e `.capas/` (miniaturas da biblioteca)
- Falhas e avisos ficam registrados no arquivo musicas_nao_baixadas.txt
- Configurações e login ficam em `%USERPROFILE%\.music_downloader\config.json`

## Troubleshooting

Erro: FFmpeg não encontrado
- Instale ou reinstale FFmpeg com winget install FFmpeg
- Feche e abra o terminal novamente

Erro ao ativar ambiente virtual no PowerShell

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

Pouco espaço em disco
- O app interrompe o processo para evitar corromper a operação
- Libere espaço e execute novamente

## Roadmap

- Exportar histórico de downloads
- Presets por estilo (House, Tech House, Trance, etc.)
- Filtros adicionais de versão (radio edit, remix, live)
- Pacote executável para distribuição simplificada

## Aviso Importante

Use este projeto de forma responsável, respeitando direitos autorais e os termos de uso das plataformas.

## Autor

Desenvolvido para acelerar workflow musical real de DJ, com foco em praticidade, velocidade e organização.

