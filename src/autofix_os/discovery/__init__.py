"""Discovery package."""

from autofix_os.discovery.language_detector import DiscoveryResult, discover
from autofix_os.discovery.manifest_parser import discover_test_commands

__all__ = ["DiscoveryResult", "discover", "discover_test_commands"]