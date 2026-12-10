# Downloader YouTube

Baixe vídeos ou playlists do YouTube em **MP4** ou **MP3**, com interface Flet e engine **yt-dlp**.

## Requisitos

- Python 3.11+
- [FFmpeg](https://ffmpeg.org/download.html) no `PATH` (obrigatório para MP3 e para juntar vídeo+áudio)

## Instalação

```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

## Uso

```bash
flet run main.py
```

Ou:

```bash
python main.py
```

1. Cole o link do vídeo ou da playlist
2. Escolha o **tipo** (**MP4** ou **MP3**)
3. No **preview**, aperte play (vídeo em baixa no MP4; áudio em baixa no MP3)
4. Escolha a qualidade e clique em **Baixar**
5. Use o botão de pasta para abrir `videos/` (MP4) ou `convertidos/` (MP3)

## Pastas de saída

| Formato | Pasta |
|---------|--------|
| Vídeo (MP4) | `videos/` |
| Áudio (MP3) | `convertidos/` |

As pastas são criadas automaticamente.
