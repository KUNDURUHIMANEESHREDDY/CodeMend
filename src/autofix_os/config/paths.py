"""Platform-aware paths for CodeMend configuration, data, and artifacts."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import platformdirs

from autofix_os.security.file_modes import secure_dir

APP_NAME = "AutoFixOS"
APP_AUTHOR = "AutoFixOS"


@dataclass
class AppPaths:
    config_dir: Path
    config_file: Path
    data_dir: Path
    db_path: Path
    artifacts_dir: Path
    worktrees_dir: Path

    def ensure_directories(self) -> None:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        self.worktrees_dir.mkdir(parents=True, exist_ok=True)
        for directory in (
            self.config_dir,
            self.data_dir,
            self.artifacts_dir,
            self.worktrees_dir,
        ):
            secure_dir(directory)


def get_default_paths(custom_data_dir: Path | None = None, custom_config_dir: Path | None = None) -> AppPaths:
    # Check environment variable overrides first
    env_config_dir = os.environ.get("AUTOFIX_CONFIG_DIR")
    env_data_dir = os.environ.get("AUTOFIX_DATA_DIR")

    if custom_config_dir:
        config_dir = custom_config_dir
    elif env_config_dir:
        config_dir = Path(env_config_dir)
    else:
        config_dir = Path(platformdirs.user_config_dir(APP_NAME, APP_AUTHOR))

    if custom_data_dir:
        data_dir = custom_data_dir
    elif env_data_dir:
        data_dir = Path(env_data_dir)
    else:
        data_dir = Path(platformdirs.user_data_dir(APP_NAME, APP_AUTHOR))

    config_file = config_dir / "config.toml"
    db_path = data_dir / "autofix.db"
    artifacts_dir = data_dir / "artifacts"
    worktrees_dir = data_dir / "worktrees"

    return AppPaths(
        config_dir=config_dir,
        config_file=config_file,
        data_dir=data_dir,
        db_path=db_path,
        artifacts_dir=artifacts_dir,
        worktrees_dir=worktrees_dir,
    )
