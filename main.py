"""Downloader YouTube — fluxo: link → preview → download."""

from __future__ import annotations

import threading
import time

import flet as ft
import flet_video as ftv

import downloader


DISPLAY = "Outfit"
BODY = "IBM Plex Sans"
BODY_MED = "IBM Plex Medium"
MONO = "IBM Plex Mono"

GRAPHITE = "#1B1E26"
SURFACE = "#262A34"
SURFACE_2 = "#2F3440"
LINE = "#3A4050"
INK = "#EEF0F4"
MUTED = "#9AA1AE"
FAINT = "#6F7685"
ACCENT = "#F0A05A"
ACCENT_SOFT = "#3A2E24"
DANGER = "#E5735C"
TAB_ON = "#EEF0F4"
TAB_OFF = "#6F7685"


def _fmt_duration(seconds: int | None) -> str:
    if not seconds:
        return ""
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def main(page: ft.Page) -> None:
    page.title = "Downloader YouTube"
    page.theme_mode = ft.ThemeMode.DARK
    page.padding = 0
    page.bgcolor = GRAPHITE
    page.fonts = {
        DISPLAY: "fonts/Outfit-Bold.ttf",
        "Outfit Semi": "fonts/Outfit-SemiBold.ttf",
        BODY: "fonts/IBMPlexSans-Regular.ttf",
        BODY_MED: "fonts/IBMPlexSans-Medium.ttf",
        MONO: "fonts/IBMPlexMono-Regular.ttf",
    }
    page.theme = ft.Theme(
        color_scheme_seed=ACCENT,
        font_family=BODY,
        surfaces=ft.ThemeSurfaces.NEUTRAL,
    )
    page.window.width = 860
    page.window.height = 760
    page.window.min_width = 700
    page.window.min_height = 640
    page.window.resizable = True

    cancel_flag = {"value": False}
    busy = {"value": False}
    as_mp3 = {"value": False}
    selected_quality = {"value": None}
    qualities = {"items": []}
    probe_token = {"value": 0}
    debounce_token = {"value": 0}
    last_probed = {"url": "", "as_mp3": None}

    def safe_update() -> None:
        try:
            page.update()
        except RuntimeError:
            pass

    # —— 1. Link ——
    url_field = ft.TextField(
        hint_text="Cole o link do YouTube",
        expand=True,
        filled=True,
        bgcolor=SURFACE_2,
        cursor_color=ACCENT,
        text_style=ft.TextStyle(font_family=BODY, size=15, color=INK),
        hint_style=ft.TextStyle(font_family=BODY, size=14, color=FAINT),
        content_padding=ft.Padding.symmetric(horizontal=16, vertical=14),
        border={
            ft.ControlState.DEFAULT: ft.OutlineInputBorder(
                border_radius=ft.BorderRadius.all(12),
                side=ft.BorderSide(1, LINE),
            ),
            ft.ControlState.FOCUSED: ft.OutlineInputBorder(
                border_radius=ft.BorderRadius.all(12),
                side=ft.BorderSide(1.5, ACCENT),
            ),
            ft.ControlState.HOVERED: ft.OutlineInputBorder(
                border_radius=ft.BorderRadius.all(12),
                side=ft.BorderSide(1, MUTED),
            ),
            ft.ControlState.DISABLED: ft.OutlineInputBorder(
                border_radius=ft.BorderRadius.all(12),
                side=ft.BorderSide(1, LINE),
            ),
        },
    )

    # —— 2. Preview ——
    preview_title = ft.Text(
        "Preview",
        size=18,
        font_family=DISPLAY,
        color=INK,
    )
    preview_meta = ft.Text(
        "Aguardando link…",
        size=12,
        font_family=BODY,
        color=MUTED,
    )
    preview_badge = ft.Text(
        "",
        size=11,
        font_family=MONO,
        color=ACCENT,
        visible=False,
    )

    preview_image = ft.Image(
        src="",
        fit=ft.BoxFit.COVER,
        visible=False,
        expand=True,
    )
    preview_video = ftv.Video(
        playlist=[],
        autoplay=False,
        muted=False,
        volume=100,
        controls=True,
        fill_color=GRAPHITE,
        aspect_ratio=16 / 9,
        visible=True,
        expand=True,
    )
    preview_overlay_text = ft.Text(
        "Cole o link — o player aparece aqui",
        size=13,
        color=FAINT,
        font_family=BODY,
    )
    preview_overlay = ft.Container(
        expand=True,
        bgcolor="#12141A",
        alignment=ft.Alignment.CENTER,
        content=ft.Column(
            alignment=ft.MainAxisAlignment.CENTER,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=8,
            tight=True,
            controls=[
                ft.Icon(ft.Icons.SMART_DISPLAY_OUTLINED, size=40, color=FAINT),
                preview_overlay_text,
            ],
        ),
    )
    preview_stage = ft.Container(
        height=280,
        bgcolor="#12141A",
        border_radius=ft.BorderRadius.all(14),
        clip_behavior=ft.ClipBehavior.HARD_EDGE,
        content=ft.Stack(
            expand=True,
            controls=[preview_video, preview_image, preview_overlay],
        ),
    )

    # —— 2. Tipo (antes do preview) ——
    tab_mp4 = ft.Container(
        ink=True,
        padding=ft.Padding.symmetric(horizontal=16, vertical=10),
        content=ft.Text("MP4", size=13, font_family=BODY_MED, color=TAB_ON),
        border=ft.Border(bottom=ft.BorderSide(2, ACCENT)),
    )
    tab_mp3 = ft.Container(
        ink=True,
        padding=ft.Padding.symmetric(horizontal=16, vertical=10),
        content=ft.Text("MP3", size=13, font_family=BODY_MED, color=TAB_OFF),
        border=ft.Border(bottom=ft.BorderSide(2, ft.Colors.TRANSPARENT)),
    )
    quality_hint = ft.Text(
        "Qualidades após o preview",
        size=12,
        color=FAINT,
        font_family=BODY,
    )
    quality_chips = ft.Row(spacing=8, wrap=True, run_spacing=8, controls=[])

    # —— 3. Download ——
    progress = ft.ProgressBar(
        value=0,
        color=ACCENT,
        bgcolor=LINE,
        bar_height=4,
        border_radius=ft.BorderRadius.all(4),
    )
    status_text = ft.Text("Aguardando", size=12, color=MUTED, font_family=BODY, expand=True)
    percent_text = ft.Text("0%", size=12, color=INK, font_family=MONO)

    download_label = ft.Text("Baixar", size=14, font_family="Outfit Semi", color=GRAPHITE)
    download_btn = ft.Container(
        height=48,
        expand=True,
        bgcolor=ACCENT,
        border_radius=ft.BorderRadius.all(12),
        alignment=ft.Alignment.CENTER,
        ink=True,
        content=ft.Row(
            tight=True,
            spacing=8,
            alignment=ft.MainAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.DOWNLOAD_ROUNDED, size=18, color=GRAPHITE),
                download_label,
            ],
        ),
    )
    open_btn = ft.Container(
        height=48,
        width=48,
        bgcolor=SURFACE_2,
        border_radius=ft.BorderRadius.all(12),
        alignment=ft.Alignment.CENTER,
        ink=True,
        tooltip="Abrir pasta",
        content=ft.Icon(ft.Icons.FOLDER_OPEN_ROUNDED, size=18, color=INK),
    )
    cancel_btn = ft.Container(
        height=48,
        width=48,
        bgcolor=SURFACE_2,
        border_radius=ft.BorderRadius.all(12),
        alignment=ft.Alignment.CENTER,
        ink=True,
        opacity=0.4,
        tooltip="Parar",
        content=ft.Icon(ft.Icons.STOP_ROUNDED, size=18, color=DANGER),
    )

    log_list = ft.ListView(expand=True, spacing=6, auto_scroll=True)

    async def stop_preview_async() -> None:
        try:
            await preview_video.pause()
        except Exception:
            pass
        try:
            await preview_video.stop()
        except Exception:
            pass

    def show_preview_placeholder() -> None:
        page.run_task(stop_preview_async)
        preview_video.playlist = []
        preview_image.visible = False
        preview_overlay_text.value = "Cole o link — o player aparece aqui"
        preview_overlay.visible = True
        preview_badge.visible = False
        preview_badge.value = ""
        safe_update()

    async def load_preview_player(url: str) -> None:
        preview_video.playlist = [ftv.VideoMedia(url)]
        preview_video.autoplay = False
        preview_video.muted = False
        preview_video.volume = 100
        preview_video.visible = True
        preview_image.visible = False
        preview_overlay.visible = False
        safe_update()
        try:
            await preview_video.jump_to(0)
            await preview_video.pause()
        except Exception:
            pass
        safe_update()

    def play_preview_url(url: str, *, label: str, audio_only: bool) -> None:
        kind = "áudio" if audio_only else "vídeo"
        preview_badge.value = f"player · {kind} · {label} · aperte play"
        preview_badge.visible = True
        page.run_task(load_preview_player, url)
        safe_update()

    def show_preview_media(
        *,
        want_mp3: bool,
        video_url: str | None,
        thumb: str | None,
        label: str | None,
    ) -> None:
        if video_url:
            play_preview_url(
                video_url,
                label=label or ("baixa" if not want_mp3 else "áudio"),
                audio_only=want_mp3,
            )
            return

        page.run_task(stop_preview_async)
        preview_video.playlist = []
        if not want_mp3 and thumb:
            preview_image.src = thumb
            preview_image.visible = True
            preview_overlay.visible = False
            preview_badge.value = "sem stream · thumbnail"
            preview_badge.visible = True
            safe_update()
            return

        show_preview_placeholder()

    def paint_format() -> None:
        selected = as_mp3["value"]
        tab_mp4.content.color = TAB_OFF if selected else TAB_ON
        tab_mp3.content.color = TAB_ON if selected else TAB_OFF
        tab_mp4.border = ft.Border(
            bottom=ft.BorderSide(2, ft.Colors.TRANSPARENT if selected else ACCENT)
        )
        tab_mp3.border = ft.Border(
            bottom=ft.BorderSide(2, ACCENT if selected else ft.Colors.TRANSPARENT)
        )
        safe_update()

    def clear_qualities(message: str) -> None:
        qualities["items"] = []
        selected_quality["value"] = None
        quality_chips.controls = []
        quality_hint.value = message
        quality_hint.visible = True
        safe_update()

    def paint_quality_chips() -> None:
        chips = []
        for option in qualities["items"]:
            selected = selected_quality["value"] == option.value
            chips.append(
                ft.Container(
                    ink=True,
                    padding=ft.Padding.symmetric(horizontal=12, vertical=8),
                    bgcolor=ACCENT_SOFT if selected else SURFACE_2,
                    border=ft.Border.all(1, ACCENT if selected else LINE),
                    border_radius=ft.BorderRadius.all(20),
                    data=option.value,
                    on_click=select_quality,
                    content=ft.Text(
                        option.label,
                        size=12,
                        font_family=BODY_MED,
                        color=ACCENT if selected else INK,
                    ),
                )
            )
        quality_chips.controls = chips
        quality_hint.visible = False
        safe_update()

    def select_quality(e: ft.ControlEvent) -> None:
        if busy["value"]:
            return
        selected_quality["value"] = e.control.data
        paint_quality_chips()
        label = next(
            (item.label for item in qualities["items"] if item.value == e.control.data),
            e.control.data,
        )
        status_text.value = f"Qualidade · {label}"
        safe_update()

    def apply_preview(info: downloader.PreviewInfo) -> None:
        qualities["items"] = info.qualities
        if not info.qualities:
            clear_qualities("Nenhuma qualidade encontrada")
        else:
            preferred = info.qualities[0].value
            if as_mp3["value"]:
                preferred = next(
                    (
                        item.value
                        for item in info.qualities
                        if "fonte" in item.detail or item.detail == "padrão"
                    ),
                    next(
                        (item.value for item in info.qualities if item.value == "192"),
                        info.qualities[0].value,
                    ),
                )
            selected_quality["value"] = preferred
            paint_quality_chips()

        preview_title.value = info.title
        bits = []
        if info.uploader:
            bits.append(info.uploader)
        dur = _fmt_duration(info.duration)
        if dur:
            bits.append(dur)
        bits.append("MP3" if as_mp3["value"] else "MP4")
        preview_meta.value = " · ".join(bits)

        show_preview_media(
            want_mp3=bool(as_mp3["value"]),
            video_url=info.preview_url,
            thumb=info.thumbnail,
            label=info.preview_label,
        )
        status_text.value = "Pronto para baixar"
        progress.value = 0
        percent_text.value = "0%"
        safe_update()

    def run_probe(token: int, url: str, want_mp3: bool) -> None:
        try:
            info = downloader.probe_preview(url, as_mp3=want_mp3)
            if token != probe_token["value"]:
                return
            last_probed["url"] = url
            last_probed["as_mp3"] = want_mp3
            apply_preview(info)
            append_log(f"preview · {info.title[:48]}{'…' if len(info.title) > 48 else ''}")
            if info.preview_label:
                append_log(f"stream · {info.preview_label}")
        except Exception as exc:
            if token != probe_token["value"]:
                return
            clear_qualities("Não foi possível ler este link")
            preview_title.value = "Falha ao carregar"
            preview_meta.value = "Confira a URL e tente de novo"
            show_preview_placeholder()
            status_text.value = "Erro no preview"
            append_log(f"probe · {exc}")
            safe_update()

    def request_probe(*, force: bool = False) -> None:
        if busy["value"]:
            return
        url = (url_field.value or "").strip()
        if not url:
            clear_qualities("Qualidades após o preview")
            preview_title.value = "Preview"
            preview_meta.value = "Cole o link para carregar o player…"
            show_preview_placeholder()
            status_text.value = "Aguardando"
            safe_update()
            return
        if not downloader.looks_like_youtube_url(url):
            clear_qualities("Use um endereço do YouTube")
            status_text.value = "Link inválido"
            preview_overlay_text.value = "Link inválido do YouTube"
            preview_overlay.visible = True
            safe_update()
            return
        if (
            not force
            and last_probed["url"] == url
            and last_probed["as_mp3"] == as_mp3["value"]
        ):
            return

        probe_token["value"] += 1
        token = probe_token["value"]
        clear_qualities("Carregando player…")
        preview_title.value = "Carregando player…"
        if as_mp3["value"]:
            preview_meta.value = "Buscando áudio em baixa…"
            status_text.value = "Lendo áudio…"
        else:
            preview_meta.value = "Buscando vídeo em baixa…"
            status_text.value = "Lendo vídeo…"
        preview_overlay_text.value = "Carregando player…"
        preview_overlay.visible = True
        preview_image.visible = False
        percent_text.value = "…"
        progress.value = None
        safe_update()
        page.run_thread(lambda: run_probe(token, url, bool(as_mp3["value"])))

    def schedule_probe(_: ft.ControlEvent | None = None) -> None:
        debounce_token["value"] += 1
        token = debounce_token["value"]

        def later() -> None:
            time.sleep(0.35)
            if token != debounce_token["value"]:
                return
            request_probe()

        threading.Thread(target=later, daemon=True).start()

    def choose_mp4(_: ft.ControlEvent) -> None:
        if busy["value"]:
            return
        as_mp3["value"] = False
        paint_format()
        request_probe(force=True)

    def choose_mp3(_: ft.ControlEvent) -> None:
        if busy["value"]:
            return
        as_mp3["value"] = True
        paint_format()
        request_probe(force=True)

    tab_mp4.on_click = choose_mp4
    tab_mp3.on_click = choose_mp3
    url_field.on_change = schedule_probe
    url_field.on_blur = lambda _: request_probe()
    url_field.on_submit = lambda _: request_probe(force=True)

    def append_log(message: str) -> None:
        log_list.controls.append(
            ft.Text(message, size=11, color=MUTED, font_family=MONO, selectable=True)
        )
        safe_update()

    def set_busy(is_busy: bool) -> None:
        busy["value"] = is_busy
        url_field.disabled = is_busy
        download_btn.opacity = 0.75 if is_busy else 1
        download_label.value = "Baixando…" if is_busy else "Baixar"
        cancel_btn.opacity = 1 if is_busy else 0.4
        tab_mp4.opacity = 0.5 if is_busy else 1
        tab_mp3.opacity = 0.5 if is_busy else 1
        quality_chips.opacity = 0.55 if is_busy else 1
        safe_update()

    def on_progress(value: float | None, detail: str) -> None:
        progress.value = value
        status_text.value = detail
        percent_text.value = "…" if value is None else f"{int(value * 100)}%"
        safe_update()

    def run_download() -> None:
        try:
            downloader.download(
                url_field.value or "",
                as_mp3=bool(as_mp3["value"]),
                quality=selected_quality["value"],
                on_progress=on_progress,
                on_log=append_log,
                cancel_check=lambda: cancel_flag["value"],
            )
            status_text.value = "Concluído"
            progress.value = 1
            percent_text.value = "100%"
        except downloader.DownloadCancelled:
            status_text.value = "Cancelado"
            progress.value = 0
            percent_text.value = "0%"
        except Exception as exc:
            status_text.value = "Erro"
            progress.value = 0
            percent_text.value = "0%"
            append_log(f"erro · {exc}")
        finally:
            cancel_flag["value"] = False
            set_busy(False)

    def start_download(_: ft.ControlEvent) -> None:
        if busy["value"]:
            return
        url = (url_field.value or "").strip()
        if not url:
            append_log("informe um link")
            status_text.value = "Link obrigatório"
            safe_update()
            return
        if not selected_quality["value"]:
            append_log("aguarde o preview / escolha uma qualidade")
            status_text.value = "Escolha a qualidade"
            request_probe(force=True)
            safe_update()
            return
        cancel_flag["value"] = False
        progress.value = None
        percent_text.value = "…"
        status_text.value = "Preparando…"
        set_busy(True)
        page.run_thread(run_download)

    def cancel_download(_: ft.ControlEvent) -> None:
        if not busy["value"]:
            return
        cancel_flag["value"] = True
        status_text.value = "Cancelando…"
        append_log("cancelamento solicitado")

    def open_output(_: ft.ControlEvent) -> None:
        try:
            downloader.open_folder(bool(as_mp3["value"]))
            append_log(f"pasta · {downloader.output_dir(bool(as_mp3['value']))}")
        except Exception as exc:
            append_log(f"falha ao abrir pasta · {exc}")

    async def close_app(_: ft.ControlEvent) -> None:
        await page.window.close()

    download_btn.on_click = start_download
    open_btn.on_click = open_output
    cancel_btn.on_click = cancel_download

    downloader.ensure_dirs()

    header = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        controls=[
            ft.Text("Downloader YouTube", size=22, font_family=DISPLAY, color=INK),
            ft.Container(
                ink=True,
                on_click=close_app,
                padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                content=ft.Text("fechar", size=12, font_family=BODY_MED, color=MUTED),
            ),
        ],
    )

    section_link = ft.Column(
        spacing=8,
        tight=True,
        controls=[
            ft.Text("1 · Link", size=11, font_family=BODY_MED, color=FAINT),
            url_field,
        ],
    )

    section_type = ft.Column(
        spacing=8,
        tight=True,
        controls=[
            ft.Text("2 · Tipo", size=11, font_family=BODY_MED, color=FAINT),
            ft.Row(spacing=4, controls=[tab_mp4, tab_mp3]),
            ft.Text(
                "MP4 = vídeo baixo · MP3 = áudio baixo · play manual",
                size=12,
                color=FAINT,
                font_family=BODY,
            ),
        ],
    )

    section_preview = ft.Column(
        spacing=10,
        tight=True,
        controls=[
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Text("3 · Preview", size=11, font_family=BODY_MED, color=FAINT),
                    preview_badge,
                ],
            ),
            preview_stage,
            preview_title,
            preview_meta,
        ],
    )

    section_download = ft.Column(
        spacing=12,
        tight=True,
        controls=[
            ft.Text("4 · Download", size=11, font_family=BODY_MED, color=FAINT),
            quality_hint,
            quality_chips,
            ft.Row(spacing=10, controls=[download_btn, open_btn, cancel_btn]),
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[status_text, percent_text],
            ),
            progress,
        ],
    )

    body = ft.Container(
        expand=True,
        gradient=ft.LinearGradient(
            begin=ft.Alignment(-1, -1),
            end=ft.Alignment(1, 1),
            colors=[GRAPHITE, "#1F232D", "#181B22"],
        ),
        padding=ft.Padding.symmetric(horizontal=28, vertical=24),
        content=ft.Column(
            expand=True,
            spacing=18,
            scroll=ft.ScrollMode.AUTO,
            controls=[
                header,
                section_link,
                section_type,
                section_preview,
                section_download,
                ft.Container(height=1, bgcolor=LINE),
                ft.Text("Atividade", size=11, font_family=BODY_MED, color=FAINT),
                ft.Container(height=120, content=log_list),
            ],
        ),
    )

    page.add(body)
    append_log("fluxo · link → tipo → preview → download")


if __name__ == "__main__":
    ft.run(main, assets_dir="assets")
