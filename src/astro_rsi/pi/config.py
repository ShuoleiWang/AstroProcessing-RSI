"""Machine configuration: where PixInsight, the catalogues and the RC-Astro folder are.

The configuration is a JSON file at ``~/.config/astro-rsi/config.json``, or where
``ASTRO_RSI_CONFIG`` points; ``config.example.json`` lists every key.
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG = Path("~/.config/astro-rsi/config.json")
CONFIG_ENV = "ASTRO_RSI_CONFIG"

_PATH_KEYS = ("pixinsight_app", "rcastro_dir")
_LIST_KEYS = ("gaia_dr3_files", "gaia_dr3sp_files", "mars_files")
_NAME_KEYS = ("qe_curve", "white_reference")
_ALL_KEYS = frozenset(_PATH_KEYS + _LIST_KEYS + _NAME_KEYS + ("filter_curves",))
DEFAULT_OTHER_PIXINSIGHT_WAIT = 600.0
DEFAULT_SETTINGS_QUIET = 60.0
MAX_WAIT = 1800.0
_OPTIONAL_KEYS = {
    "other_pixinsight_wait_seconds": DEFAULT_OTHER_PIXINSIGHT_WAIT,
    "settings_quiet_seconds": DEFAULT_SETTINGS_QUIET,
}


class ConfigError(ValueError):
    """The configuration file is missing, unreadable or malformed."""


@dataclass(frozen=True)
class Config:
    """This machine's PixInsight installation, catalogues, curve names and waits."""

    pixinsight_app: Path  # the PixInsight.app bundle
    gaia_dr3_files: tuple[Path, ...]
    gaia_dr3sp_files: tuple[Path, ...]
    mars_files: tuple[Path, ...]
    filter_curves: Mapping[str, str]  # engine FILTER token -> curve name in filters.xspd
    qe_curve: str  # sensor QE curve name in filters.xspd
    white_reference: str  # name in white-references.xspd
    rcastro_dir: Path  # holds the RC-Astro models and settings file
    # how long a session waits for a PixInsight it did not launch to exit before it refuses to
    # start (the RC-Astro settings file is shared); optional key, at most 30 minutes
    other_pixinsight_wait_seconds: float = DEFAULT_OTHER_PIXINSIGHT_WAIT
    # after such an instance left, how long the settings file must stay unchanged before it is
    # copied (its own chain may still put its backup back); inside the wait above
    settings_quiet_seconds: float = DEFAULT_SETTINGS_QUIET

    @property
    def executable(self) -> Path:
        """The PixInsight program inside the bundle."""
        return self.pixinsight_app / "Contents" / "MacOS" / "PixInsight"

    @property
    def install_dir(self) -> Path:
        """The folder holding PixInsight.app, bin/ and library/."""
        return self.pixinsight_app.parent

    @property
    def rcastro_settings(self) -> Path:
        """The RC-Astro settings file (it is never opened, only copied and compared)."""
        return self.rcastro_dir / "rc-astro.cfg"


def _path(key: str, value: object) -> Path:
    """An absolute path from a non-empty string, ``~`` expanded."""
    if not isinstance(value, str) or not value:
        raise ConfigError(f"{key}: expected a non-empty path string, got {value!r}")
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ConfigError(f"{key}: path must be absolute (or start with ~): {value!r}")
    return path


def parse_config(data: object, source: str = "config") -> Config:
    """Validate a decoded JSON object; every key but `other_pixinsight_wait_seconds` and
    `settings_quiet_seconds` is required, unknown keys are refused."""
    if not isinstance(data, dict):
        raise ConfigError(f"{source}: expected a JSON object")
    unknown = sorted(set(data) - _ALL_KEYS - set(_OPTIONAL_KEYS))
    if unknown:
        raise ConfigError(f"{source}: unknown keys {unknown}")
    missing = sorted(_ALL_KEYS - set(data))
    if missing:
        raise ConfigError(f"{source}: missing keys {missing}")
    paths = {k: _path(k, data[k]) for k in _PATH_KEYS}
    lists: dict[str, tuple[Path, ...]] = {}
    for key in _LIST_KEYS:
        value = data[key]
        if not isinstance(value, list):
            raise ConfigError(f"{key}: expected a list of paths")
        lists[key] = tuple(_path(f"{key}[{i}]", v) for i, v in enumerate(value))
    names = {}
    for key in _NAME_KEYS:
        value = data[key]
        if not isinstance(value, str) or not value.strip():
            raise ConfigError(f"{key}: expected a non-empty name")
        names[key] = value
    curves = data["filter_curves"]
    if not isinstance(curves, dict):
        raise ConfigError("filter_curves: expected an object of filter name -> curve name")
    for k, v in curves.items():
        if not k or not isinstance(v, str) or not v.strip():
            raise ConfigError(f"filter_curves[{k!r}]: expected a non-empty curve name")
    waits = {}
    for key, default in _OPTIONAL_KEYS.items():
        wait = data.get(key, default)
        if (
            isinstance(wait, bool)
            or not isinstance(wait, (int, float))
            or not math.isfinite(wait)
            or not 0 <= wait <= MAX_WAIT
        ):
            raise ConfigError(f"{key}: expected seconds from 0 to {MAX_WAIT:.0f}, got {wait!r}")
        waits[key] = float(wait)
    if paths["pixinsight_app"].suffix != ".app":
        raise ConfigError(
            f"pixinsight_app: expected the .app bundle, got {data['pixinsight_app']!r}"
        )
    return Config(
        pixinsight_app=paths["pixinsight_app"],
        gaia_dr3_files=lists["gaia_dr3_files"],
        gaia_dr3sp_files=lists["gaia_dr3sp_files"],
        mars_files=lists["mars_files"],
        filter_curves=dict(curves),
        qe_curve=names["qe_curve"],
        white_reference=names["white_reference"],
        rcastro_dir=paths["rcastro_dir"],
        **waits,
    )


def config_path() -> Path:
    """Where the configuration is read from: ``ASTRO_RSI_CONFIG`` or the default path."""
    env = os.environ.get(CONFIG_ENV)
    return Path(env).expanduser() if env else DEFAULT_CONFIG.expanduser()


def load_config(path: Path | None = None) -> Config:
    """Read and validate the configuration at ``path`` (default `config_path`)."""
    path = path or config_path()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(
            f"no configuration at {path}; copy config.example.json there "
            f"(or set {CONFIG_ENV}) and fill in this machine's paths"
        ) from None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path}: not valid JSON ({exc})") from None
    return parse_config(data, str(path))
