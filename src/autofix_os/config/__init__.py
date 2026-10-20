"""Configuration package for AutoFix OS."""

from autofix_os.config.loader import init_default_config_file, load_config
from autofix_os.config.paths import AppPaths, get_default_paths
from autofix_os.config.redaction import redact_dict, redact_string
from autofix_os.config.schema import AutoFixConfig
from autofix_os.config.settings import Settings, settings

__all__ = [
    "AppPaths",
    "AutoFixConfig",
    "Settings",
    "get_default_paths",
    "init_default_config_file",
    "load_config",
    "redact_dict",
    "redact_string",
    "settings",
]
