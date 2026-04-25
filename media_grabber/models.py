from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal
import uuid

MediaType = Literal["video", "audio"]
ThemeMode = Literal["auto", "light", "dark"]
JobStatus = Literal["queued", "running", "completed", "failed", "skipped"]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _clamp_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, parsed))


@dataclass(slots=True)
class StyleConfig:
    theme_mode: ThemeMode = "auto"
    primary_color: str = "#0f766e"
    accent_color: str = "#d97706"
    font_family: str = "'Sora', 'Segoe UI', sans-serif"
    card_radius_px: int = 14
    custom_css: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "StyleConfig":
        payload = data or {}
        theme_mode = str(payload.get("theme_mode", "auto")).lower()
        if theme_mode not in {"auto", "light", "dark"}:
            theme_mode = "auto"

        style = cls(
            theme_mode=theme_mode,
            primary_color=str(payload.get("primary_color", "#0f766e")).strip() or "#0f766e",
            accent_color=str(payload.get("accent_color", "#d97706")).strip() or "#d97706",
            font_family=str(payload.get("font_family", "'Sora', 'Segoe UI', sans-serif")).strip()
            or "'Sora', 'Segoe UI', sans-serif",
            card_radius_px=_clamp_int(payload.get("card_radius_px", 14), default=14, minimum=0, maximum=40),
            custom_css=str(payload.get("custom_css", "")),
        )
        return style

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class DownloadSource:
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    name: str = ""
    url: str = ""
    target_folder_id: str = ""
    target_folder: str = ""
    media_type: MediaType = "video"
    download_subtitles: bool = True
    subtitle_language: str = ""
    auto_sync: bool = False
    check_interval_minutes: int = 30
    enabled: bool = True
    audio_format: str = "mp3"
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "DownloadSource":
        payload = data or {}
        media_type = str(payload.get("media_type", "video")).lower()
        if media_type not in {"video", "audio"}:
            media_type = "video"

        audio_format = str(payload.get("audio_format", "mp3")).lower()
        if audio_format not in {"mp3", "m4a", "wav", "flac", "opus"}:
            audio_format = "mp3"

        return cls(
            id=str(payload.get("id") or uuid.uuid4().hex),
            name=str(payload.get("name", "")).strip(),
            url=str(payload.get("url", "")).strip(),
            target_folder_id=str(payload.get("target_folder_id") or payload.get("destination_id", "")).strip(),
            target_folder=str(payload.get("target_folder", "")).strip(),
            media_type=media_type,
            download_subtitles=bool(payload.get("download_subtitles", True)),
            subtitle_language=str(payload.get("subtitle_language", "")).strip(),
            auto_sync=bool(payload.get("auto_sync", False)),
            check_interval_minutes=_clamp_int(
                payload.get("check_interval_minutes", 30),
                default=30,
                minimum=5,
                maximum=24 * 60,
            ),
            enabled=bool(payload.get("enabled", True)),
            audio_format=audio_format,
            created_at=str(payload.get("created_at") or utc_now_iso()),
            updated_at=str(payload.get("updated_at") or utc_now_iso()),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def effective_name(self) -> str:
        return self.name or self.url

    def effective_subtitle_language(self, default_language: str) -> str:
        return (self.subtitle_language or default_language).strip() or "en"

    def touch(self) -> None:
        self.updated_at = utc_now_iso()


@dataclass(slots=True)
class TargetFolderProfile:
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    name: str = ""
    path: str = ""
    media_type: MediaType = "video"
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "TargetFolderProfile":
        payload = data or {}
        media_type = str(payload.get("media_type", "video")).lower()
        if media_type not in {"video", "audio"}:
            media_type = "video"

        return cls(
            id=str(payload.get("id") or uuid.uuid4().hex),
            name=str(payload.get("name", "")).strip(),
            path=str(payload.get("path", "")).strip(),
            media_type=media_type,
            created_at=str(payload.get("created_at") or utc_now_iso()),
            updated_at=str(payload.get("updated_at") or utc_now_iso()),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def effective_name(self) -> str:
        return self.name or self.path

    def touch(self) -> None:
        self.updated_at = utc_now_iso()


@dataclass(slots=True)
class AppSettings:
    default_subtitle_language: str = "en"
    default_target_folder_id: str = ""
    scheduler_enabled: bool = True
    style: StyleConfig = field(default_factory=StyleConfig)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "AppSettings":
        payload = data or {}
        return cls(
            default_subtitle_language=str(payload.get("default_subtitle_language", "en")).strip() or "en",
            default_target_folder_id=str(
                payload.get("default_target_folder_id") or payload.get("default_destination_id", "")
            ).strip(),
            scheduler_enabled=bool(payload.get("scheduler_enabled", True)),
            style=StyleConfig.from_dict(payload.get("style", {})),
        )

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["style"] = self.style.to_dict()
        return payload


@dataclass(slots=True)
class AppConfig:
    settings: AppSettings = field(default_factory=AppSettings)
    target_folders: list[TargetFolderProfile] = field(default_factory=list)
    sources: list[DownloadSource] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "AppConfig":
        payload = data or {}
        target_folder_payload = payload.get("target_folders", payload.get("destinations", []))
        target_folders = [
            TargetFolderProfile.from_dict(item)
            for item in target_folder_payload
            if isinstance(item, dict)
        ]
        source_payload = payload.get("sources", [])
        sources = [DownloadSource.from_dict(item) for item in source_payload if isinstance(item, dict)]

        return cls(
            settings=AppSettings.from_dict(payload.get("settings", {})),
            target_folders=target_folders,
            sources=sources,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "settings": self.settings.to_dict(),
            "target_folders": [target_folder.to_dict() for target_folder in self.target_folders],
            "sources": [source.to_dict() for source in self.sources],
        }

    def target_folder_by_id(self, target_folder_id: str) -> TargetFolderProfile | None:
        for target_folder in self.target_folders:
            if target_folder.id == target_folder_id:
                return target_folder
        return None

    def source_by_id(self, source_id: str) -> DownloadSource | None:
        for source in self.sources:
            if source.id == source_id:
                return source
        return None


@dataclass(slots=True)
class DownloadJob:
    id: str
    source_id: str
    source_name: str
    reason: str
    status: JobStatus = "queued"
    message: str = "Queued"
    created_at: str = field(default_factory=utc_now_iso)
    started_at: str = ""
    finished_at: str = ""
    files: list[str] = field(default_factory=list)
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
