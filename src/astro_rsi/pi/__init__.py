"""The PixInsight bridge: configuration, doctor, step builders, TIFF export and the session
runner.

`run_session` runs a ``PiSession`` (see ``astro_rsi.contracts``) in a new, unattended
PixInsight instance and verifies every saved file by reading it back; the builders in
`steps` make its steps, each wrapping one PixInsight process with every parameter explicit.
"""

from . import steps
from .config import Config, ConfigError, config_path, load_config
from .doctor import DoctorReport, doctor
from .export import TiffCheck, save_tiff16, verify_tiff16
from .runner import run_session

__all__ = [
    "Config",
    "ConfigError",
    "DoctorReport",
    "TiffCheck",
    "config_path",
    "doctor",
    "load_config",
    "run_session",
    "save_tiff16",
    "steps",
    "verify_tiff16",
]
