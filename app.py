from __future__ import annotations

import json
import os
from pathlib import Path
import re
import socket
from typing import Any

from nicegui import app, ui

from media_grabber.downloader import DownloadManager
from media_grabber.models import AppConfig, AppSettings, DownloadSource, StyleConfig, TargetFolderProfile, utc_now_iso
from media_grabber.scheduler import SourceScheduler
from media_grabber.store import ConfigStore


DATA_DIR = Path("data")
CONFIG_PATH = DATA_DIR / "config.json"
DEFAULT_DOWNLOAD_FOLDER = str(Path.home() / "Downloads")

STORE = ConfigStore(CONFIG_PATH)
DOWNLOADER = DownloadManager(max_workers=3)
SCHEDULER = SourceScheduler(STORE, DOWNLOADER)

HEX_COLOR_PATTERN = re.compile(r"^#[0-9a-fA-F]{6}$")

ui.add_head_html(
    """
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=Sora:wght@400;600;700&display=swap" rel="stylesheet">
""",
    shared=True,
)


def choose_run_port(start_port: int, max_attempts: int = 25) -> int:
    for port in range(start_port, start_port + max_attempts):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("0.0.0.0", port))
            except OSError:
                continue
            return port
    raise RuntimeError(f"No free TCP port found in range {start_port}-{start_port + max_attempts - 1}")


def media_type_label(media_type: str) -> str:
    return "Audio + Video" if media_type == "video" else "Audio only"


def target_folder_option_label(target_folder: TargetFolderProfile) -> str:
    return f"{target_folder.effective_name()} | {target_folder.path} | {media_type_label(target_folder.media_type)}"


def source_target_folder(config: AppConfig, source: DownloadSource) -> TargetFolderProfile | None:
    if source.target_folder_id:
        linked = config.target_folder_by_id(source.target_folder_id)
        if linked is not None:
            return linked

    for target_folder in config.target_folders:
        if target_folder.path == source.target_folder and target_folder.media_type == source.media_type:
            return target_folder

    return None


def default_target_folder(config: AppConfig) -> TargetFolderProfile | None:
    default_id = config.settings.default_target_folder_id.strip()
    if default_id:
        preferred = config.target_folder_by_id(default_id)
        if preferred is not None:
            return preferred

    if config.target_folders:
        return config.target_folders[0]
    return None


def seed_target_folders_if_missing() -> None:
    def _mutate(config: AppConfig) -> None:
        if not config.target_folders:
            seen_keys: set[tuple[str, str]] = set()
            seeded: list[TargetFolderProfile] = []
            for source in config.sources:
                path = source.target_folder.strip() or DEFAULT_DOWNLOAD_FOLDER
                media_type = source.media_type
                key = (path, media_type)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                seeded.append(
                    TargetFolderProfile(
                        name=f"{Path(path).name or 'Folder'} ({'Video' if media_type == 'video' else 'Audio'})",
                        path=path,
                        media_type=media_type,
                    )
                )

            if seeded:
                config.target_folders = seeded
            else:
                config.target_folders = [
                    TargetFolderProfile(
                        name="Default Video Folder",
                        path=DEFAULT_DOWNLOAD_FOLDER,
                        media_type="video",
                    )
                ]

        for source in config.sources:
            if source.target_folder_id:
                continue
            for target_folder in config.target_folders:
                if target_folder.path == source.target_folder and target_folder.media_type == source.media_type:
                    source.target_folder_id = target_folder.id
                    source.touch()
                    break

        if config.target_folders:
            current_default = config.settings.default_target_folder_id.strip()
            if not current_default or config.target_folder_by_id(current_default) is None:
                config.settings.default_target_folder_id = config.target_folders[0].id

    STORE.mutate(_mutate)


def sync_sources_for_target_folder(target_folder_id: str) -> None:
    def _mutate(config: AppConfig) -> None:
        target_folder = config.target_folder_by_id(target_folder_id)
        if target_folder is None:
            return

        for source in config.sources:
            if source.target_folder_id != target_folder_id:
                continue
            source.target_folder = target_folder.path
            source.media_type = target_folder.media_type
            source.touch()

    STORE.mutate(_mutate)


def render_header(active_page: str) -> None:
    with ui.header(elevated=True).classes("items-center justify-between"):
        with ui.column().classes("gap-0"):
            ui.label("Media Grabber").classes("mg-title text-2xl font-bold")
            ui.label("NiceGUI + yt-dlp").classes("text-xs opacity-75")
        with ui.row().classes("items-center gap-3"):
            if active_page == "home":
                ui.badge("Home", color="primary").classes("mg-chip")
            else:
                ui.link("Home", "/").classes("text-sm")

            if active_page == "settings":
                ui.badge("Settings", color="primary").classes("mg-chip")
            else:
                ui.link("Settings", "/settings").classes("text-sm")


def sanitize_theme_mode(raw_value: str) -> str:
    value = (raw_value or "auto").strip().lower()
    if value not in {"auto", "light", "dark"}:
        return "auto"
    return value


def sanitize_color(raw_value: str, fallback: str) -> str:
    value = (raw_value or "").strip()
    if not value.startswith("#"):
        value = f"#{value}"
    if HEX_COLOR_PATTERN.fullmatch(value):
        return value.lower()
    return fallback


def hex_to_rgba(color: str, alpha: float) -> str:
    hex_value = sanitize_color(color, "#000000")
    red = int(hex_value[1:3], 16)
    green = int(hex_value[3:5], 16)
    blue = int(hex_value[5:7], 16)
    return f"rgba({red}, {green}, {blue}, {max(0.0, min(alpha, 1.0)):.3f})"


def build_theme_css(style: StyleConfig) -> str:
    primary_glow = hex_to_rgba(style.primary_color, 0.35)
    accent_glow = hex_to_rgba(style.accent_color, 0.28)
    primary_soft = hex_to_rgba(style.primary_color, 0.14)
    accent_soft = hex_to_rgba(style.accent_color, 0.18)

    return f"""
:root {{
    --mg-primary: {style.primary_color};
    --mg-accent: {style.accent_color};
    --mg-radius: {style.card_radius_px}px;
}}

body {{
    font-family: {style.font_family};
    background:
        radial-gradient(circle at 16% 20%, {primary_glow} 0%, transparent 42%),
        radial-gradient(circle at 82% 14%, {accent_glow} 0%, transparent 45%),
        linear-gradient(140deg, #f8f7f3 0%, #edf1f7 100%);
    min-height: 100vh;
}}

body.body--dark {{
    background:
        radial-gradient(circle at 18% 22%, {primary_soft} 0%, transparent 40%),
        radial-gradient(circle at 80% 16%, {accent_soft} 0%, transparent 42%),
        linear-gradient(145deg, #121822 0%, #1b2130 100%);
}}

.mg-title {{
    letter-spacing: 0.03em;
}}

.mg-card {{
    border-radius: var(--mg-radius);
    border: 1px solid rgba(255, 255, 255, 0.22);
    backdrop-filter: blur(8px);
}}

.body--dark .mg-card {{
    border: 1px solid rgba(255, 255, 255, 0.08);
}}

.mg-chip {{
    border-radius: calc(var(--mg-radius) * 0.7);
    border: 1px solid rgba(0, 0, 0, 0.08);
}}

.body--dark .mg-chip {{
    border: 1px solid rgba(255, 255, 255, 0.12);
}}

.q-btn.bg-primary {{
    background: linear-gradient(110deg, var(--mg-primary), var(--mg-accent)) !important;
}}

.mg-code {{
    font-family: 'IBM Plex Mono', monospace;
}}

@media (max-width: 720px) {{
    body {{
        background:
            radial-gradient(circle at 30% 10%, {primary_glow} 0%, transparent 50%),
            linear-gradient(160deg, #f8f7f3 0%, #e8edf3 100%);
    }}

    body.body--dark {{
        background:
            radial-gradient(circle at 22% 12%, {primary_soft} 0%, transparent 45%),
            linear-gradient(165deg, #121822 0%, #1a2434 100%);
    }}
}}

{style.custom_css}
""".strip()


async def apply_theme_css(style: StyleConfig) -> None:
    css_text = build_theme_css(style)
    payload = json.dumps(css_text)
    await ui.run_javascript(
        """
const id = 'media-grabber-theme';
let styleTag = document.getElementById(id);
if (!styleTag) {
  styleTag = document.createElement('style');
  styleTag.id = id;
  document.head.appendChild(styleTag);
}
"""
        + f"styleTag.textContent = {payload};"
    )


async def apply_dark_mode(theme_mode: str, dark_mode) -> None:
    mode = sanitize_theme_mode(theme_mode)
    if mode == "dark":
        dark_mode.enable()
        return
    if mode == "light":
        dark_mode.disable()
        return

    prefers_dark = await ui.run_javascript("return window.matchMedia('(prefers-color-scheme: dark)').matches;")
    if bool(prefers_dark):
        dark_mode.enable()
    else:
        dark_mode.disable()


async def apply_page_theme() -> tuple[AppConfig, Any]:
    config = STORE.get_config()
    dark_mode = ui.dark_mode()
    await apply_theme_css(config.settings.style)
    await apply_dark_mode(config.settings.style.theme_mode, dark_mode)
    return config, dark_mode


def save_source(source: DownloadSource) -> None:
    STORE.upsert_source(source)
    SCHEDULER.reload()


def update_source_flag(source_id: str, *, enabled: bool | None = None, auto_sync: bool | None = None) -> bool:
    config = STORE.get_config()
    source = config.source_by_id(source_id)
    if source is None:
        return False

    if enabled is not None:
        source.enabled = enabled
    if auto_sync is not None:
        source.auto_sync = auto_sync

    source.touch()
    save_source(source)
    return True


@app.on_startup
def on_startup() -> None:
    seed_target_folders_if_missing()
    SCHEDULER.start()
    SCHEDULER.reload()


@app.on_shutdown
def on_shutdown() -> None:
    SCHEDULER.shutdown()
    DOWNLOADER.shutdown()


@ui.page("/")
async def home_page() -> None:
    await apply_page_theme()
    render_header("home")

    def open_source_dialog(existing: DownloadSource | None = None) -> None:
        source = existing or DownloadSource(target_folder=DEFAULT_DOWNLOAD_FOLDER)
        active = STORE.get_config()
        target_folders = sorted(active.target_folders, key=lambda item: (item.effective_name().lower(), item.path.lower()))
        if not target_folders:
            ui.notify("No target folders configured. Open Settings first.", type="warning")
            return

        target_by_id = {target_folder.id: target_folder for target_folder in target_folders}
        selected_target = source_target_folder(active, source)
        if selected_target is None:
            selected_target = default_target_folder(active)
        selected_target_id = selected_target.id if selected_target else target_folders[0].id

        with ui.dialog() as dialog, ui.card().classes("mg-card").style("width: min(900px, 95vw);"):
            ui.label("Edit Source" if existing else "Add Source").classes("text-xl font-semibold")

            with ui.row().classes("w-full gap-4").style("flex-wrap: wrap;"):
                name_input = ui.input("Name (optional)", value=source.name).classes("w-full").style("flex: 1 1 320px;")
                url_input = ui.input("Video, playlist, or channel URL", value=source.url).classes("w-full").style(
                    "flex: 2 1 460px;"
                )
                target_folder_select = ui.select(
                    {target_folder.id: target_folder_option_label(target_folder) for target_folder in target_folders},
                    value=selected_target_id,
                    label="Target folder profile",
                ).classes("w-full").style("flex: 1 1 460px;")
                target_folder_preview = ui.label("").classes("text-xs mg-code")

            with ui.row().classes("w-full gap-4").style("flex-wrap: wrap;"):
                audio_format_select = ui.select(
                    ["mp3", "m4a", "wav", "flac", "opus"],
                    value=source.audio_format,
                    label="Audio format",
                ).style("flex: 1 1 260px;")
                interval_input = ui.number(
                    "Auto-sync every minutes",
                    value=source.check_interval_minutes,
                    min=5,
                    step=5,
                    precision=0,
                ).style("flex: 1 1 180px;")

            download_subtitles_switch = ui.switch("Download subtitles", value=source.download_subtitles)
            subtitle_language_input = ui.input(
                "Subtitle language override (optional, e.g. en, de, fr)",
                value=source.subtitle_language,
            ).classes("w-full")

            with ui.row().classes("w-full gap-4"):
                auto_sync_switch = ui.switch("Enable auto-sync", value=source.auto_sync)
                enabled_switch = ui.switch("Source enabled", value=source.enabled)

            def current_target_folder() -> TargetFolderProfile | None:
                return target_by_id.get(str(target_folder_select.value or ""))

            def update_target_preview() -> None:
                selected = current_target_folder()
                if selected is None:
                    target_folder_preview.set_text("No target folder selected")
                    audio_format_select.set_visibility(False)
                    return

                target_folder_preview.set_text(
                    f"Folder: {selected.path} | Mode: {media_type_label(selected.media_type)}"
                )
                audio_format_select.set_visibility(selected.media_type == "audio")

            target_folder_select.on("update:model-value", lambda _: update_target_preview())
            update_target_preview()

            def submit() -> None:
                url = str(url_input.value or "").strip()
                selected = current_target_folder()
                if not url.startswith(("http://", "https://")):
                    ui.notify("Please enter a valid HTTP or HTTPS URL", type="negative")
                    return
                if selected is None:
                    ui.notify("Target folder profile is required", type="negative")
                    return

                interval = int(interval_input.value or 30)
                interval = max(5, interval)
                audio_format = str(audio_format_select.value or "mp3").lower()
                if audio_format not in {"mp3", "m4a", "wav", "flac", "opus"}:
                    audio_format = "mp3"

                common_kwargs = {
                    "name": str(name_input.value or "").strip(),
                    "url": url,
                    "target_folder_id": selected.id,
                    "target_folder": str(Path(selected.path).expanduser()),
                    "media_type": selected.media_type,
                    "download_subtitles": bool(download_subtitles_switch.value),
                    "subtitle_language": str(subtitle_language_input.value or "").strip(),
                    "auto_sync": bool(auto_sync_switch.value),
                    "check_interval_minutes": interval,
                    "enabled": bool(enabled_switch.value),
                    "audio_format": audio_format,
                    "updated_at": utc_now_iso(),
                }

                if existing:
                    updated = DownloadSource(
                        id=existing.id,
                        created_at=existing.created_at,
                        **common_kwargs,
                    )
                    save_source(updated)
                    ui.notify("Source updated", type="positive")
                else:
                    created = DownloadSource(**common_kwargs)
                    save_source(created)
                    ui.notify("Source added", type="positive")

                scheduler_overview.refresh()
                source_list.refresh()
                dialog.close()

            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("Cancel", on_click=dialog.close).props("flat")
                ui.button("Save", on_click=submit).props("color=primary")

        dialog.open()

    def queue_download(source: DownloadSource) -> None:
        active_config = STORE.get_config()
        _, accepted, message = DOWNLOADER.submit(
            source=source,
            default_subtitle_language=active_config.settings.default_subtitle_language,
            reason="manual",
        )
        ui.notify(message, type="positive" if accepted else "warning")
        jobs_list.refresh()

    def remove_source(source_id: str) -> None:
        if STORE.remove_source(source_id):
            SCHEDULER.reload()
            scheduler_overview.refresh()
            source_list.refresh()
            ui.notify("Source removed", type="warning")
            return
        ui.notify("Source not found", type="negative")

    with ui.column().classes("w-full").style("max-width: 1200px; margin: 0 auto; padding: 20px; gap: 18px;"):
        with ui.row().classes("w-full gap-4").style("flex-wrap: wrap; align-items: stretch;"):
            with ui.card().classes("mg-card").style("flex: 1 1 420px;"):
                ui.label("Add Source").classes("text-lg font-semibold")
                ui.label(
                    "Create source rules from pre-configured target folders. Use Settings to manage folders and app theme."
                ).classes("text-sm")
                ui.button("Add source", icon="add", on_click=lambda: open_source_dialog()).props("color=primary")

                active_config = STORE.get_config()
                active_target_count = len(active_config.target_folders)
                default_target = default_target_folder(active_config)
                ui.label(f"Configured target folders: {active_target_count}").classes("text-xs opacity-75")
                if default_target is not None:
                    ui.label(f"Default: {default_target.effective_name()}").classes("text-xs opacity-75")

            with ui.card().classes("mg-card").style("flex: 1 1 360px;"):
                ui.label("Scheduler Overview").classes("text-lg font-semibold")
                ui.label(
                    "Background checks and auto-download status for enabled channel/playlist sources."
                ).classes("text-sm")
                ui.separator()

                @ui.refreshable
                def scheduler_overview() -> None:
                    active = STORE.get_config()
                    total_sources = len(active.sources)
                    auto_sync_count = sum(1 for item in active.sources if item.enabled and item.auto_sync)
                    with ui.row().classes("w-full gap-2"):
                        ui.badge(f"{total_sources} source(s)", color="primary").classes("mg-chip")
                        ui.badge(f"{auto_sync_count} auto-sync", color="secondary").classes("mg-chip")
                        scheduler_state = "on" if active.settings.scheduler_enabled else "off"
                        ui.badge(f"scheduler {scheduler_state}", color="positive" if scheduler_state == "on" else "grey").classes(
                            "mg-chip"
                        )

                scheduler_overview()

        with ui.row().classes("w-full gap-4").style("flex-wrap: wrap; align-items: flex-start;"):
            with ui.column().style("flex: 1 1 700px; gap: 12px;"):
                ui.label("Configured Sources").classes("text-xl font-semibold")

                @ui.refreshable
                def source_list() -> None:
                    active = STORE.get_config()
                    if not active.sources:
                        with ui.card().classes("mg-card w-full"):
                            ui.label("No sources configured yet").classes("text-base")
                            ui.label("Use Add source to begin.").classes("text-sm opacity-80")
                        return

                    ordered_sources = sorted(active.sources, key=lambda item: item.updated_at, reverse=True)

                    def on_enabled_change(source_id: str, value: bool) -> None:
                        update_source_flag(source_id, enabled=value)
                        scheduler_overview.refresh()
                        source_list.refresh()

                    def on_auto_sync_change(source_id: str, value: bool) -> None:
                        update_source_flag(source_id, auto_sync=value)
                        scheduler_overview.refresh()
                        source_list.refresh()

                    for source in ordered_sources:
                        target_folder = source_target_folder(active, source)
                        with ui.card().classes("mg-card w-full"):
                            with ui.row().classes("w-full items-center justify-between"):
                                ui.label(source.effective_name()).classes("text-lg font-semibold")
                                ui.badge(source.media_type.upper(), color="primary").classes("mg-chip")

                            ui.label(source.url).classes("text-sm opacity-80")
                            if target_folder is not None:
                                ui.label(f"Target profile: {target_folder.effective_name()}").classes("text-sm")
                            ui.label(f"Folder: {source.target_folder}").classes("text-sm mg-code")

                            with ui.row().classes("w-full gap-2"):
                                ui.label(
                                    f"Subtitles: {'on' if source.download_subtitles else 'off'}"
                                ).classes("text-xs")
                                ui.label(
                                    f"Language: {source.subtitle_language or active.settings.default_subtitle_language}"
                                ).classes("text-xs")
                                ui.label(
                                    f"Auto-sync interval: {source.check_interval_minutes} min"
                                ).classes("text-xs")

                            with ui.row().classes("w-full gap-3"):
                                ui.switch(
                                    "Enabled",
                                    value=source.enabled,
                                    on_change=lambda event, source_id=source.id: on_enabled_change(
                                        source_id, bool(event.value)
                                    ),
                                )
                                ui.switch(
                                    "Auto-sync",
                                    value=source.auto_sync,
                                    on_change=lambda event, source_id=source.id: on_auto_sync_change(
                                        source_id, bool(event.value)
                                    ),
                                )

                            with ui.row().classes("w-full justify-end gap-2"):
                                ui.button(
                                    "Download now",
                                    icon="download",
                                    on_click=lambda active_source=source: queue_download(active_source),
                                ).props("color=primary")
                                ui.button(
                                    "Edit",
                                    icon="edit",
                                    on_click=lambda active_source=source: open_source_dialog(active_source),
                                ).props("flat")
                                ui.button(
                                    "Delete",
                                    icon="delete",
                                    on_click=lambda source_id=source.id: remove_source(source_id),
                                ).props("flat color=negative")

                source_list()

            with ui.column().style("flex: 1 1 320px; gap: 12px;"):
                ui.label("Recent Jobs").classes("text-xl font-semibold")

                @ui.refreshable
                def jobs_list() -> None:
                    jobs = DOWNLOADER.list_jobs(limit=30)
                    if not jobs:
                        with ui.card().classes("mg-card w-full"):
                            ui.label("No jobs yet").classes("text-base")
                        return

                    status_color = {
                        "queued": "secondary",
                        "running": "primary",
                        "completed": "positive",
                        "skipped": "warning",
                        "failed": "negative",
                    }

                    for job in jobs:
                        with ui.card().classes("mg-card w-full"):
                            with ui.row().classes("w-full items-center justify-between"):
                                ui.label(job.source_name).classes("text-base font-semibold")
                                ui.badge(job.status.upper(), color=status_color.get(job.status, "grey"))

                            ui.label(job.message).classes("text-sm")
                            ui.label(f"Reason: {job.reason}").classes("text-xs opacity-80")
                            if job.files:
                                preview = job.files[:3]
                                for filename in preview:
                                    ui.label(filename).classes("mg-code text-xs")
                                remaining = len(job.files) - len(preview)
                                if remaining > 0:
                                    ui.label(f"+ {remaining} more file(s)").classes("text-xs opacity-75")
                            if job.error:
                                ui.label(job.error).classes("text-xs text-negative")

                jobs_list()

        ui.timer(3.0, jobs_list.refresh)
        ui.timer(8.0, scheduler_overview.refresh)


@ui.page("/settings")
async def settings_page() -> None:
    _, dark_mode = await apply_page_theme()
    render_header("settings")

    def open_target_folder_dialog(existing: TargetFolderProfile | None = None) -> None:
        target_folder = existing or TargetFolderProfile(path=DEFAULT_DOWNLOAD_FOLDER, media_type="video")

        with ui.dialog() as dialog, ui.card().classes("mg-card").style("width: min(820px, 95vw);"):
            ui.label("Edit Target Folder" if existing else "Add Target Folder").classes("text-xl font-semibold")

            name_input = ui.input("Name", value=target_folder.name).classes("w-full")
            path_input = ui.input("Folder path", value=target_folder.path or DEFAULT_DOWNLOAD_FOLDER).classes("w-full")
            media_type_select = ui.select(
                {"video": "Audio + Video", "audio": "Audio only"},
                value=target_folder.media_type,
                label="Download mode",
            ).classes("w-full")

            def submit() -> None:
                path_value = str(path_input.value or "").strip()
                media_type = str(media_type_select.value or "video").strip().lower()
                if not path_value:
                    ui.notify("Folder path is required", type="negative")
                    return
                if media_type not in {"video", "audio"}:
                    ui.notify("Invalid download mode", type="negative")
                    return

                normalized_path = str(Path(path_value).expanduser())
                name_value = str(name_input.value or "").strip()
                if not name_value:
                    base_name = Path(normalized_path).name or "Target Folder"
                    name_value = f"{base_name} ({'Video' if media_type == 'video' else 'Audio'})"

                if existing:
                    updated = TargetFolderProfile(
                        id=existing.id,
                        created_at=existing.created_at,
                        name=name_value,
                        path=normalized_path,
                        media_type=media_type,
                    )
                    STORE.upsert_target_folder(updated)
                    sync_sources_for_target_folder(updated.id)
                    ui.notify("Target folder updated", type="positive")
                else:
                    created = TargetFolderProfile(
                        name=name_value,
                        path=normalized_path,
                        media_type=media_type,
                    )
                    updated_config = STORE.upsert_target_folder(created)
                    if not updated_config.settings.default_target_folder_id.strip():
                        updated_settings = updated_config.settings
                        updated_settings.default_target_folder_id = created.id
                        STORE.update_settings(updated_settings)
                    ui.notify("Target folder added", type="positive")

                source_target_folders.refresh()
                dialog.close()

            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("Cancel", on_click=dialog.close).props("flat")
                ui.button("Save", on_click=submit).props("color=primary")

        dialog.open()

    def remove_target_folder(target_folder_id: str) -> None:
        active = STORE.get_config()
        target_folder = active.target_folder_by_id(target_folder_id)
        if target_folder is None:
            ui.notify("Target folder not found", type="negative")
            return
        if len(active.target_folders) <= 1:
            ui.notify("At least one target folder is required", type="warning")
            return

        linked_sources = [
            source
            for source in active.sources
            if source.target_folder_id == target_folder.id
            or (
                not source.target_folder_id
                and source.target_folder == target_folder.path
                and source.media_type == target_folder.media_type
            )
        ]
        if linked_sources:
            ui.notify(
                f"Cannot delete target folder. It is used by {len(linked_sources)} source(s).",
                type="warning",
            )
            return

        if STORE.remove_target_folder(target_folder_id):
            refreshed = STORE.get_config()
            if refreshed.settings.default_target_folder_id == target_folder_id:
                updated_settings = refreshed.settings
                replacement = refreshed.target_folders[0].id if refreshed.target_folders else ""
                updated_settings.default_target_folder_id = replacement
                STORE.update_settings(updated_settings)
            source_target_folders.refresh()
            ui.notify("Target folder removed", type="warning")
            return
        ui.notify("Target folder not found", type="negative")

    with ui.column().classes("w-full").style("max-width: 1200px; margin: 0 auto; padding: 20px; gap: 18px;"):
        with ui.row().classes("w-full gap-4").style("flex-wrap: wrap; align-items: stretch;"):
            with ui.card().classes("mg-card").style("flex: 1 1 420px;"):
                ui.label("Global Settings").classes("text-lg font-semibold")
                active_config = STORE.get_config()
                active_settings = active_config.settings
                default_subtitle_input = ui.input(
                    "Default subtitle language",
                    value=active_settings.default_subtitle_language,
                ).classes("w-full")
                ordered_target_folders = sorted(
                    active_config.target_folders,
                    key=lambda item: (item.effective_name().lower(), item.path.lower()),
                )
                target_folder_options = {
                    target_folder.id: target_folder_option_label(target_folder)
                    for target_folder in ordered_target_folders
                }
                initial_default_target = active_settings.default_target_folder_id.strip()
                if initial_default_target not in target_folder_options and target_folder_options:
                    initial_default_target = next(iter(target_folder_options))
                default_target_folder_select = ui.select(
                    target_folder_options,
                    value=initial_default_target,
                    label="Default target folder profile",
                ).classes("w-full")
                scheduler_enabled_switch = ui.switch("Enable background scheduler", value=active_settings.scheduler_enabled)
                theme_mode_select = ui.select(
                    {
                        "auto": "Auto (match system)",
                        "light": "Light",
                        "dark": "Dark",
                    },
                    value=active_settings.style.theme_mode,
                    label="Theme mode",
                )

                with ui.row().classes("w-full gap-3"):
                    primary_color_input = ui.input("Primary color", value=active_settings.style.primary_color)
                    primary_color_input.props("type=color")
                    accent_color_input = ui.input("Accent color", value=active_settings.style.accent_color)
                    accent_color_input.props("type=color")

                font_family_input = ui.input(
                    "Font family",
                    value=active_settings.style.font_family,
                ).classes("w-full")
                radius_label = ui.label(f"Card radius: {active_settings.style.card_radius_px}px")
                radius_slider = ui.slider(min=0, max=40, value=active_settings.style.card_radius_px, step=1)
                custom_css_input = ui.textarea(
                    "Custom CSS",
                    value=active_settings.style.custom_css,
                    placeholder="Optional CSS overrides",
                ).props("autogrow")

                def update_radius_label(event) -> None:
                    raw_value = event.args if hasattr(event, "args") else None
                    try:
                        radius_value = int(float(raw_value))
                    except (TypeError, ValueError):
                        radius_value = int(radius_slider.value or 0)
                    radius_label.set_text(f"Card radius: {radius_value}px")

                radius_slider.on("update:model-value", update_radius_label)

                async def save_settings() -> None:
                    latest_config = STORE.get_config()
                    selected_default_target_id = str(default_target_folder_select.value or "").strip()
                    if latest_config.target_folder_by_id(selected_default_target_id) is None and latest_config.target_folders:
                        selected_default_target_id = latest_config.target_folders[0].id

                    new_style = StyleConfig(
                        theme_mode=sanitize_theme_mode(str(theme_mode_select.value or "auto")),
                        primary_color=sanitize_color(str(primary_color_input.value or ""), "#0f766e"),
                        accent_color=sanitize_color(str(accent_color_input.value or ""), "#d97706"),
                        font_family=str(font_family_input.value or "'Sora', 'Segoe UI', sans-serif").strip()
                        or "'Sora', 'Segoe UI', sans-serif",
                        card_radius_px=max(0, min(40, int(radius_slider.value or 14))),
                        custom_css=str(custom_css_input.value or ""),
                    )

                    new_settings = AppSettings(
                        default_subtitle_language=str(default_subtitle_input.value or "en").strip() or "en",
                        default_target_folder_id=selected_default_target_id,
                        scheduler_enabled=bool(scheduler_enabled_switch.value),
                        style=new_style,
                    )
                    STORE.update_settings(new_settings)
                    SCHEDULER.reload()
                    await apply_theme_css(new_style)
                    await apply_dark_mode(new_style.theme_mode, dark_mode)
                    ui.notify("Settings saved", type="positive")

                ui.button("Save settings", on_click=save_settings).props("color=primary")

            with ui.card().classes("mg-card").style("flex: 1 1 360px;"):
                ui.label("Target Folder Profiles").classes("text-lg font-semibold")
                ui.label(
                    "Configure reusable target folders and download mode. Sources on Home must select one profile."
                ).classes("text-sm")
                ui.button("Add target folder", icon="add", on_click=lambda: open_target_folder_dialog()).props(
                    "color=primary"
                )
                ui.separator()

                @ui.refreshable
                def source_target_folders() -> None:
                    active = STORE.get_config()
                    if not active.target_folders:
                        ui.label("No target folders yet").classes("text-sm")
                        return

                    ordered = sorted(active.target_folders, key=lambda item: item.updated_at, reverse=True)
                    for target_folder in ordered:
                        linked_count = sum(
                            1
                            for source in active.sources
                            if source.target_folder_id == target_folder.id
                            or (
                                not source.target_folder_id
                                and source.target_folder == target_folder.path
                                and source.media_type == target_folder.media_type
                            )
                        )
                        with ui.card().classes("mg-card w-full"):
                            with ui.row().classes("w-full items-center justify-between"):
                                ui.label(target_folder.effective_name()).classes("text-base font-semibold")
                                ui.badge(target_folder.media_type.upper(), color="primary").classes("mg-chip")

                            ui.label(target_folder.path).classes("text-xs mg-code")
                            ui.label(f"Linked sources: {linked_count}").classes("text-xs opacity-80")

                            with ui.row().classes("w-full justify-end gap-2"):
                                ui.button(
                                    "Edit",
                                    icon="edit",
                                    on_click=lambda active_target=target_folder: open_target_folder_dialog(active_target),
                                ).props("flat")
                                ui.button(
                                    "Delete",
                                    icon="delete",
                                    on_click=lambda target_id=target_folder.id: remove_target_folder(target_id),
                                ).props("flat color=negative")

                source_target_folders()


if __name__ in {"__main__", "__mp_main__"}:
    preferred_port = int(os.environ.get("MEDIA_GRABBER_PORT", "8080"))
    ui.run(title="Media Grabber", port=choose_run_port(preferred_port))
