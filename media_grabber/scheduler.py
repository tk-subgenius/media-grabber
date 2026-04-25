from __future__ import annotations

from datetime import datetime, timedelta, timezone
import threading

from apscheduler.schedulers.background import BackgroundScheduler

from .downloader import DownloadManager
from .store import ConfigStore


class SourceScheduler:
    def __init__(self, store: ConfigStore, downloader: DownloadManager) -> None:
        self._store = store
        self._downloader = downloader
        self._scheduler = BackgroundScheduler(timezone="UTC")
        self._lock = threading.RLock()
        self._started = False

    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            self._scheduler.start()
            self._started = True

    def shutdown(self) -> None:
        with self._lock:
            if not self._started:
                return
            self._scheduler.shutdown(wait=False)
            self._started = False

    def reload(self) -> None:
        config = self._store.get_config()

        with self._lock:
            if not config.settings.scheduler_enabled:
                for job in self._scheduler.get_jobs():
                    self._scheduler.remove_job(job.id)
                return

            if not self._started:
                self._scheduler.start()
                self._started = True

            desired_job_ids: dict[str, tuple[str, int]] = {}
            for source in config.sources:
                if not source.enabled or not source.auto_sync:
                    continue
                interval = max(5, source.check_interval_minutes)
                desired_job_ids[self._job_id(source.id)] = (source.id, interval)

            existing_job_ids = {job.id for job in self._scheduler.get_jobs()}
            for job_id in existing_job_ids - set(desired_job_ids):
                self._scheduler.remove_job(job_id)

            for job_id, (source_id, interval) in desired_job_ids.items():
                self._scheduler.add_job(
                    self._run_source,
                    trigger="interval",
                    minutes=interval,
                    id=job_id,
                    args=[source_id],
                    replace_existing=True,
                    max_instances=1,
                    coalesce=True,
                    misfire_grace_time=90,
                    next_run_time=datetime.now(timezone.utc) + timedelta(seconds=15),
                )

    def scheduled_count(self) -> int:
        with self._lock:
            return len(self._scheduler.get_jobs())

    def _run_source(self, source_id: str) -> None:
        config = self._store.get_config()
        source = config.source_by_id(source_id)
        if source is None:
            return
        if not config.settings.scheduler_enabled or not source.enabled or not source.auto_sync:
            return

        self._downloader.submit(
            source=source,
            default_subtitle_language=config.settings.default_subtitle_language,
            reason="auto-sync",
        )

    @staticmethod
    def _job_id(source_id: str) -> str:
        return f"source-sync:{source_id}"
