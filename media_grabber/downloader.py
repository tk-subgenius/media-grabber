from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import threading
from typing import Any, Callable
import uuid

import yt_dlp

from .models import DownloadJob, DownloadSource, utc_now_iso

JobListener = Callable[[DownloadJob], None]


class DownloadManager:
    def __init__(self, max_workers: int = 3) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="media-grabber")
        self._jobs: dict[str, DownloadJob] = {}
        self._running_source_ids: set[str] = set()
        self._listeners: list[JobListener] = []
        self._lock = threading.RLock()

    def register_listener(self, listener: JobListener) -> None:
        with self._lock:
            self._listeners.append(listener)

    def list_jobs(self, limit: int = 40) -> list[DownloadJob]:
        with self._lock:
            jobs = sorted(self._jobs.values(), key=lambda item: item.created_at, reverse=True)
            return [deepcopy(job) for job in jobs[:limit]]

    def get_job(self, job_id: str) -> DownloadJob | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return deepcopy(job) if job else None

    def submit(self, source: DownloadSource, default_subtitle_language: str, reason: str) -> tuple[str | None, bool, str]:
        with self._lock:
            if source.id in self._running_source_ids:
                return None, False, f"A job is already running for {source.effective_name()}"

            job = DownloadJob(
                id=uuid.uuid4().hex,
                source_id=source.id,
                source_name=source.effective_name(),
                reason=reason,
                status="queued",
                message="Queued",
            )
            self._jobs[job.id] = job
            self._running_source_ids.add(source.id)
            self._emit(job)

        self._executor.submit(self._run_job, job.id, deepcopy(source), default_subtitle_language)
        return job.id, True, f"Queued download for {source.effective_name()}"

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _emit(self, job: DownloadJob) -> None:
        snapshot = deepcopy(job)
        for listener in list(self._listeners):
            try:
                listener(snapshot)
            except Exception:
                continue

    def _update_job(self, job_id: str, **changes: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            for field_name, value in changes.items():
                setattr(job, field_name, value)
            self._emit(job)

    def _run_job(self, job_id: str, source: DownloadSource, default_subtitle_language: str) -> None:
        self._update_job(
            job_id,
            status="running",
            started_at=utc_now_iso(),
            message="Starting download",
        )

        try:
            target_folder = Path(source.target_folder).expanduser()
            target_folder.mkdir(parents=True, exist_ok=True)

            subtitle_language = source.effective_subtitle_language(default_subtitle_language)
            archive_path = target_folder / f".media_grabber_archive_{source.id}.txt"
            captured_files: set[Path] = set()

            def progress_hook(event: dict[str, Any]) -> None:
                if event.get("status") == "finished" and event.get("filename"):
                    captured_files.add(Path(str(event["filename"])).expanduser())

            def postprocessor_hook(event: dict[str, Any]) -> None:
                if event.get("status") != "finished":
                    return
                info = event.get("info_dict") or {}
                for key in ("filepath", "_filename"):
                    filename = info.get(key)
                    if filename:
                        captured_files.add(Path(str(filename)).expanduser())

            options = self._build_options(
                source=source,
                target_folder=target_folder,
                archive_path=archive_path,
                subtitle_language=subtitle_language,
                progress_hook=progress_hook,
                postprocessor_hook=postprocessor_hook,
            )

            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(source.url, download=True)
                captured_files.update(self._collect_media_files(info, ydl, source))

            existing_media_files = self._existing_files(captured_files)
            normalized_subtitles = self._normalize_subtitles(existing_media_files, subtitle_language)
            all_files = self._existing_files(existing_media_files | normalized_subtitles)

            if all_files:
                message = f"Download completed with {len(all_files)} file(s)"
                status = "completed"
            else:
                message = "No new media found (duplicates skipped via archive)"
                status = "skipped"

            self._update_job(
                job_id,
                status=status,
                message=message,
                files=sorted(str(path) for path in all_files),
                finished_at=utc_now_iso(),
            )
        except Exception as exc:
            self._update_job(
                job_id,
                status="failed",
                message=f"Download failed: {exc}",
                error=str(exc),
                finished_at=utc_now_iso(),
            )
        finally:
            with self._lock:
                self._running_source_ids.discard(source.id)

    def _build_options(
        self,
        source: DownloadSource,
        target_folder: Path,
        archive_path: Path,
        subtitle_language: str,
        progress_hook: Callable[[dict[str, Any]], None],
        postprocessor_hook: Callable[[dict[str, Any]], None],
    ) -> dict[str, Any]:
        options: dict[str, Any] = {
            "outtmpl": str(target_folder / "%(title).180B [%(id)s].%(ext)s"),
            "download_archive": str(archive_path),
            "ignoreerrors": True,
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "windowsfilenames": False,
            "progress_hooks": [progress_hook],
            "postprocessor_hooks": [postprocessor_hook],
            "lazy_playlist": True,
            "concurrent_fragment_downloads": 4,
        }

        if source.media_type == "audio":
            options["format"] = "bestaudio/best"
            options["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": source.audio_format,
                    "preferredquality": "192",
                }
            ]
        else:
            options["format"] = "bv*+ba/b"
            options["merge_output_format"] = "mp4"

        if source.download_subtitles:
            options.update(
                {
                    "writesubtitles": True,
                    "writeautomaticsub": True,
                    "subtitleslangs": [subtitle_language],
                    "subtitlesformat": "srt/best",
                    "convertsubtitles": "srt",
                }
            )

        return options

    def _collect_media_files(self, info: dict[str, Any] | None, ydl: yt_dlp.YoutubeDL, source: DownloadSource) -> set[Path]:
        if not info:
            return set()

        media_files: set[Path] = set()
        for entry in self._iter_entries(info):
            try:
                prepared = Path(ydl.prepare_filename(entry)).expanduser()
            except Exception:
                continue

            media_files.add(prepared)
            if source.media_type == "audio":
                media_files.add(prepared.with_suffix(f".{source.audio_format}"))
            else:
                media_files.add(prepared.with_suffix(".mp4"))

        return media_files

    def _iter_entries(self, info: dict[str, Any]) -> list[dict[str, Any]]:
        entries = info.get("entries")
        if not entries:
            return [info]

        flattened: list[dict[str, Any]] = []
        for entry in entries:
            if not entry:
                continue
            flattened.extend(self._iter_entries(entry))
        return flattened

    def _existing_files(self, files: set[Path]) -> set[Path]:
        existing: set[Path] = set()
        for file in files:
            try:
                if file.exists() and file.is_file():
                    existing.add(file.resolve())
            except OSError:
                continue
        return existing

    def _normalize_subtitles(self, media_files: set[Path], subtitle_language: str) -> set[Path]:
        normalized: set[Path] = set()
        language_tokens = {
            subtitle_language.lower(),
            subtitle_language.lower().replace("-", "_"),
            subtitle_language.lower().split("-")[0],
        }

        for media_file in media_files:
            target_subtitle = media_file.with_suffix(".srt")
            if target_subtitle.exists():
                normalized.add(target_subtitle)
                continue

            candidates = sorted(media_file.parent.glob(f"{media_file.stem}*.srt"))
            if not candidates:
                continue

            chosen = None
            for candidate in candidates:
                lowered = candidate.stem.lower()
                if any(token and token in lowered for token in language_tokens):
                    chosen = candidate
                    break

            if chosen is None:
                chosen = candidates[0]

            if chosen == target_subtitle:
                normalized.add(chosen)
                continue

            try:
                chosen.rename(target_subtitle)
                normalized.add(target_subtitle)
            except OSError:
                normalized.add(chosen)

        return normalized
