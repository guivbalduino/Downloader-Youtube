"""Wrapper yt-dlp para vídeo, áudio/MP3 e playlists."""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

ROOT = Path(__file__).resolve().parent
VIDEOS_DIR = ROOT / "videos"
AUDIO_DIR = ROOT / "convertidos"

ProgressCallback = Callable[[float | None, str], None]
LogCallback = Callable[[str], None]

MP3_BITRATES = (64, 128, 192, 256, 320)


@dataclass(frozen=True)
class QualityOption:
    """Opção de qualidade exibida na UI."""

    label: str
    value: str
    detail: str = ""


@dataclass(frozen=True)
class PreviewInfo:
    """Metadados para a prévia na UI."""

    title: str
    thumbnail: str | None
    duration: int | None
    uploader: str | None
    preview_url: str | None
    preview_label: str | None
    qualities: list[QualityOption]


class DownloadCancelled(Exception):
    """Levantada quando o usuário cancela o download."""


def ensure_dirs() -> None:
    VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)


def output_dir(as_mp3: bool) -> Path:
    return AUDIO_DIR if as_mp3 else VIDEOS_DIR


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def is_playlist_url(url: str) -> bool:
    parsed = urlparse(url.strip())
    path = parsed.path.lower()
    query = parse_qs(parsed.query)
    if "list" in query and query["list"]:
        return True
    return "playlist" in path


def looks_like_youtube_url(url: str) -> bool:
    cleaned = (url or "").strip().lower()
    if not cleaned:
        return False
    return any(
        token in cleaned
        for token in (
            "youtube.com/",
            "youtu.be/",
            "music.youtube.com/",
            "youtube.com/playlist",
        )
    )


def _percent_from_hook(data: dict[str, Any]) -> float | None:
    total = data.get("total_bytes") or data.get("total_bytes_estimate")
    downloaded = data.get("downloaded_bytes")
    if not total or downloaded is None:
        return None
    return max(0.0, min(1.0, downloaded / total))


def _extract_entry(info: dict[str, Any]) -> dict[str, Any]:
    if info.get("entries"):
        for entry in info["entries"]:
            if entry:
                return entry
    return info


def _probe_info(url: str) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "extract_flat": False,
    }
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if not info:
        raise RuntimeError("Não foi possível ler os formatos deste link.")
    return _extract_entry(info)


def _video_qualities(formats: list[dict[str, Any]]) -> list[QualityOption]:
    heights: set[int] = set()
    for fmt in formats:
        height = fmt.get("height")
        vcodec = (fmt.get("vcodec") or "none").lower()
        if height and vcodec != "none":
            heights.add(int(height))

    options = [
        QualityOption(
            label="Melhor",
            value="best",
            detail="maior resolução disponível",
        )
    ]
    for height in sorted(heights, reverse=True):
        options.append(
            QualityOption(
                label=f"{height}p",
                value=str(height),
                detail=f"até {height}p",
            )
        )
    return options


def _audio_qualities(formats: list[dict[str, Any]]) -> list[QualityOption]:
    source_rates = {
        int(round(float(fmt["abr"])))
        for fmt in formats
        if fmt.get("abr") and (fmt.get("acodec") or "none").lower() != "none"
    }
    best_source = max(source_rates) if source_rates else None
    recommended = (
        min(MP3_BITRATES, key=lambda item: abs(item - best_source))
        if best_source
        else 192
    )

    options: list[QualityOption] = []
    for rate in MP3_BITRATES:
        if rate == recommended and best_source:
            detail = f"próximo da fonte (~{best_source} kbps)"
        elif rate == recommended:
            detail = "padrão"
        else:
            detail = f"{rate} kbps"
        options.append(
            QualityOption(
                label=f"{rate} kbps",
                value=str(rate),
                detail=detail,
            )
        )
    return options


def _pick_thumbnail(info: dict[str, Any]) -> str | None:
    thumbs = info.get("thumbnails") or []
    if thumbs:
        # menor resolução disponível na lista
        ranked = sorted(
            (
                (
                    int(t.get("height") or t.get("width") or 10_000),
                    t.get("url"),
                )
                for t in thumbs
                if t.get("url")
            ),
            key=lambda item: item[0],
        )
        if ranked:
            return ranked[0][1]
    thumb = info.get("thumbnail")
    return str(thumb) if thumb else None


def _lowest_video_stream(formats: list[dict[str, Any]]) -> tuple[str, str] | None:
    """Stream de vídeo+áudio na menor resolução (para preview rápido)."""
    candidates: list[tuple[int, int, str, str]] = []
    for fmt in formats:
        url = fmt.get("url")
        vcodec = (fmt.get("vcodec") or "none").lower()
        acodec = (fmt.get("acodec") or "none").lower()
        height = fmt.get("height")
        if not url or vcodec == "none":
            continue
        # progressive (vídeo+áudio) primeiro — precisa ouvir no preview
        progressive = 0 if acodec != "none" else 1
        h = int(height) if height else 9_999
        label = f"{h}p" if height else (fmt.get("format_note") or "baixa")
        candidates.append((progressive, h, str(url), str(label)))

    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]))
    _, height, url, label = candidates[0]
    if height < 9_999:
        label = f"{height}p"
    return url, label


def _lowest_audio_stream(formats: list[dict[str, Any]]) -> tuple[str, str] | None:
    """Stream só de áudio com menor bitrate (preview MP3 rápido)."""
    candidates: list[tuple[int, float, str, str]] = []
    for fmt in formats:
        url = fmt.get("url")
        acodec = (fmt.get("acodec") or "none").lower()
        vcodec = (fmt.get("vcodec") or "none").lower()
        if not url or acodec == "none":
            continue
        audio_only = 0 if vcodec == "none" else 1
        abr = float(fmt.get("abr") or fmt.get("tbr") or 9_999)
        label = f"{int(abr)} kbps" if abr < 9_999 else "áudio"
        candidates.append((audio_only, abr, str(url), label))

    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]))
    _, abr, url, label = candidates[0]
    if abr < 9_999:
        label = f"{int(abr)} kbps"
    return url, label


def list_qualities(url: str, *, as_mp3: bool) -> tuple[str, list[QualityOption]]:
    """Retorna (título, opções) disponíveis para o link e formato escolhido."""
    preview = probe_preview(url, as_mp3=as_mp3)
    return preview.title, preview.qualities


def probe_preview(url: str, *, as_mp3: bool) -> PreviewInfo:
    """Lê metadados e URL tocável de prévia (vídeo baixo ou áudio baixo)."""
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("Informe um link do YouTube.")

    info = _probe_info(cleaned)
    formats = list(info.get("formats") or [])
    qualities = _audio_qualities(formats) if as_mp3 else _video_qualities(formats)
    preview = (
        _lowest_audio_stream(formats) if as_mp3 else _lowest_video_stream(formats)
    )

    duration = info.get("duration")
    return PreviewInfo(
        title=str(info.get("title") or "Vídeo"),
        thumbnail=_pick_thumbnail(info),
        duration=int(duration) if duration is not None else None,
        uploader=str(info["uploader"]) if info.get("uploader") else None,
        preview_url=preview[0] if preview else None,
        preview_label=preview[1] if preview else None,
        qualities=qualities,
    )


def _video_format_selector(quality: str | None) -> str:
    if not quality or quality == "best":
        return "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/best"

    try:
        height = int(quality)
    except ValueError:
        return "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/best"

    return (
        f"bv*[height<={height}][ext=mp4]+ba[ext=m4a]/"
        f"b[height<={height}][ext=mp4]/"
        f"bv*[height<={height}]+ba/"
        f"best[height<={height}]/best"
    )


def build_options(
    *,
    as_mp3: bool,
    quality: str | None,
    on_progress: ProgressCallback | None,
    on_log: LogCallback | None,
    cancel_check: Callable[[], bool] | None,
) -> dict[str, Any]:
    ensure_dirs()
    target = output_dir(as_mp3)

    def progress_hook(data: dict[str, Any]) -> None:
        if cancel_check and cancel_check():
            raise DownloadCancelled("Download cancelado.")

        status = data.get("status")
        if status == "downloading":
            filename = Path(data.get("filename") or "").name or "arquivo"
            pct = _percent_from_hook(data)
            speed = data.get("_speed_str") or ""
            eta = data.get("_eta_str") or ""
            detail = f"Baixando {filename}"
            if speed:
                detail += f" · {speed}"
            if eta:
                detail += f" · ETA {eta}"
            if on_progress:
                on_progress(pct, detail)
        elif status == "finished":
            filename = Path(data.get("filename") or "").name or "arquivo"
            if on_progress:
                on_progress(1.0, f"Processando {filename}…")
            if on_log:
                on_log(f"Arquivo pronto: {filename}")
        elif status == "error":
            if on_log:
                on_log("Erro no progresso do download.")

    opts: dict[str, Any] = {
        "outtmpl": str(target / "%(title)s [%(id)s].%(ext)s"),
        "noplaylist": False,
        "ignoreerrors": False,
        "noprogress": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [progress_hook],
        "retries": 3,
        "fragment_retries": 3,
    }

    if as_mp3:
        if not ffmpeg_available():
            raise RuntimeError(
                "FFmpeg não encontrado no PATH. Instale o FFmpeg para baixar em MP3."
            )
        bitrate = quality if quality and quality.isdigit() else "192"
        opts.update(
            {
                "format": "bestaudio/best",
                "postprocessors": [
                    {
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": "mp3",
                        "preferredquality": bitrate,
                    }
                ],
            }
        )
    else:
        opts["format"] = _video_format_selector(quality)
        opts["merge_output_format"] = "mp4"

    return opts


def download(
    url: str,
    *,
    as_mp3: bool = False,
    quality: str | None = None,
    on_progress: ProgressCallback | None = None,
    on_log: LogCallback | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> Path:
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("Informe um link do YouTube.")

    if on_log:
        kind = "playlist" if is_playlist_url(cleaned) else "vídeo"
        fmt = "MP3" if as_mp3 else "vídeo"
        quality_label = quality or ("192" if as_mp3 else "best")
        suffix = f"{quality_label} kbps" if as_mp3 and quality_label.isdigit() else (
            "melhor" if quality_label == "best" else f"{quality_label}p"
        )
        on_log(f"Iniciando download ({kind} · {fmt} · {suffix})…")

    opts = build_options(
        as_mp3=as_mp3,
        quality=quality,
        on_progress=on_progress,
        on_log=on_log,
        cancel_check=cancel_check,
    )
    target = output_dir(as_mp3)

    try:
        with YoutubeDL(opts) as ydl:
            ydl.download([cleaned])
    except DownloadCancelled:
        if on_log:
            on_log("Cancelado pelo usuário.")
        raise
    except DownloadError as exc:
        message = str(exc).strip() or "Falha no download."
        if as_mp3 and "ffmpeg" in message.lower():
            message = "Falha ao converter para MP3. Verifique se o FFmpeg está instalado."
        if on_log:
            on_log(f"Erro: {message}")
        raise RuntimeError(message) from exc

    if on_progress:
        on_progress(1.0, "Concluído")
    if on_log:
        on_log(f"Salvo em: {target}")
    return target


def open_folder(as_mp3: bool) -> None:
    ensure_dirs()
    path = str(output_dir(as_mp3))
    if os.name == "nt":
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        os.system(f'open "{path}"')
    else:
        os.system(f'xdg-open "{path}"')
