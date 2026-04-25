from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import json
import threading
from typing import Callable

from .models import AppConfig, AppSettings, DownloadSource, TargetFolderProfile


class ConfigStore:
    def __init__(self, config_path: Path) -> None:
        self.config_path = config_path
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._config = self._load_from_disk()
        self._write_to_disk(self._config)

    def _load_from_disk(self) -> AppConfig:
        if not self.config_path.exists():
            return AppConfig()

        try:
            with self.config_path.open("r", encoding="utf-8") as file:
                raw_data = json.load(file)
        except (json.JSONDecodeError, OSError):
            return AppConfig()

        return AppConfig.from_dict(raw_data if isinstance(raw_data, dict) else {})

    def _write_to_disk(self, config: AppConfig) -> None:
        with self.config_path.open("w", encoding="utf-8") as file:
            json.dump(config.to_dict(), file, indent=2)

    def get_config(self) -> AppConfig:
        with self._lock:
            return deepcopy(self._config)

    def replace_config(self, config: AppConfig) -> AppConfig:
        with self._lock:
            self._config = deepcopy(config)
            self._write_to_disk(self._config)
            return deepcopy(self._config)

    def mutate(self, mutator: Callable[[AppConfig], None]) -> AppConfig:
        with self._lock:
            updated = deepcopy(self._config)
            mutator(updated)
            self._config = updated
            self._write_to_disk(self._config)
            return deepcopy(self._config)

    def upsert_source(self, source: DownloadSource) -> AppConfig:
        def _mutate(config: AppConfig) -> None:
            existing = config.source_by_id(source.id)
            source.touch()
            if existing is None:
                config.sources.append(source)
                return

            index = config.sources.index(existing)
            config.sources[index] = source

        return self.mutate(_mutate)

    def remove_source(self, source_id: str) -> bool:
        removed = False

        def _mutate(config: AppConfig) -> None:
            nonlocal removed
            original_count = len(config.sources)
            config.sources = [source for source in config.sources if source.id != source_id]
            removed = len(config.sources) != original_count

        self.mutate(_mutate)
        return removed

    def update_settings(self, settings: AppSettings) -> AppConfig:
        def _mutate(config: AppConfig) -> None:
            config.settings = settings

        return self.mutate(_mutate)

    def upsert_target_folder(self, target_folder: TargetFolderProfile) -> AppConfig:
        def _mutate(config: AppConfig) -> None:
            existing = config.target_folder_by_id(target_folder.id)
            target_folder.touch()
            if existing is None:
                config.target_folders.append(target_folder)
                return

            index = config.target_folders.index(existing)
            config.target_folders[index] = target_folder

        return self.mutate(_mutate)

    def remove_target_folder(self, target_folder_id: str) -> bool:
        removed = False

        def _mutate(config: AppConfig) -> None:
            nonlocal removed
            original_count = len(config.target_folders)
            config.target_folders = [
                target_folder for target_folder in config.target_folders if target_folder.id != target_folder_id
            ]
            removed = len(config.target_folders) != original_count

        self.mutate(_mutate)
        return removed
