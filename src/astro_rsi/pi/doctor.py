"""What this machine has for the PixInsight steps.

Everything is read from the files on disk without starting PixInsight: the bundle's
Info.plist, the module and model file names, the catalogue files and the spectrum libraries.
The RC-Astro settings file is never opened: its presence is all that is checked.
"""

from __future__ import annotations

import json
import plistlib
import re
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from .config import Config
from .steps import PROCESSES

# Module file name stem -> what the builders use from it, for the modules that ship with
# PixInsight 1.9.5. ImageSolver (``steps.solve``) is a script in the installation's src folder,
# not a module.
SHIPPED_MODULES: dict[str, tuple[str, ...]] = {
    "FITS": ("FITS reading and writing",),
    "PixelMath": ("PixelMath",),
    "IntensityTransformations": (
        "HistogramTransformation",
        "CurvesTransformation",
        "ColorSaturation",
        "MaskedStretch",
        "AutoHistogram",
    ),
    "ColorSpaces": ("ChannelCombination", "LRGBCombination", "ChannelExtraction"),
    "ColorCalibration": (
        "SpectrophotometricColorCalibration",
        "BackgroundNeutralization",
        "ColorCalibration",
    ),
    "ImageCalibration": ("SpectrophotometricFluxCalibration",),
    "Gaia": ("Gaia",),
    "GradientCorrection": ("GradientCorrection",),
    "MultiscaleProcessing": (
        "MultiscaleGradientCorrection",
        "MultiscaleLinearTransform",
        "MultiscaleMedianTransform",
        "HDRMultiscaleTransform",
    ),
    "MaskGeneration": ("RangeSelection", "StarMask"),
    "Convolution": ("Convolution", "UnsharpMask"),
    "BackgroundModelization": ("AutomaticBackgroundExtractor", "DynamicBackgroundExtraction"),
    "NoiseReduction": ("SCNR",),
    "ColorManagement": ("AssignICCProfile", "ICCProfileTransformation"),
    "ArcsinhStretch": ("ArcsinhStretch",),
    "LocalHistogramEqualization": ("LocalHistogramEqualization",),
    "Deconvolution": ("Deconvolution",),
    "TGV": ("TGVDenoise",),
    "Geometry": (
        "IntegerResample",
        "Resample",
        "Crop",
        "DynamicCrop",
        "FastRotation",
        "Rotation",
    ),
    "TIFF": ("TIFF export (save_tiff16)",),
}
# Third-party modules a user installs separately. The RC-Astro suite is required: a missing
# one is a problem, as for a shipped module.
RCASTRO_MODULE = "RCAstroSuite"
RCASTRO_MODELS = ("BlurXTerminator", "NoiseXTerminator", "StarXTerminator")
# Optional third-party modules: module file name stem -> (its process, the builder that runs
# it). Only the sessions that use the builder need the module, so a missing one is reported
# but is not a problem.
OPTIONAL_MODULES: dict[str, tuple[str, str]] = {
    "GeneralizedHyperbolicStretch": (
        "GeneralizedHyperbolicStretch",
        "generalized_hyperbolic_stretch",
    ),
    "DeepSNR": ("DeepSNR", "deep_snr"),
}
# Installation folders that hold module files: PixInsight installs its own and most
# third-party modules in bin, and some third-party modules (DeepSNR) in MacOS.
MODULE_FOLDERS = ("bin", "MacOS")


@dataclass(frozen=True)
class DoctorReport:
    """What `doctor` found; ``problems`` lists what stops the PixInsight steps from running."""

    app: Path
    version: str | None  # CFBundleShortVersionString
    build: str | None  # CFBundleVersion (the core reports its build number only at run time)
    modules: dict[str, bool]  # shipped modules and the RC-Astro suite -> found
    optional_modules: dict[str, bool]  # optional third-party modules -> found
    rcastro_models: dict[str, tuple[str, ...]]  # tool -> model package names found
    rcastro_settings_present: bool
    databases: dict[str, tuple[int, int]]  # kind -> (configured, present)
    curves: dict[str, bool]  # configured curve / white reference name -> found in the library
    problems: tuple[str, ...] = field(default_factory=tuple)
    # processes the step builders run that verified.json does not record as proven on this
    # PixInsight version (a note, not a problem)
    unproven: tuple[str, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        """True when no problem was found."""
        return not self.problems

    def to_text(self) -> str:
        """The report as lines for the console, ending with the verdict line."""
        lines = [
            f"PixInsight: {self.app.name} version {self.version or '?'} ({self.build or '?'})",
            "modules: "
            + ", ".join(f"{k} {'yes' if v else 'MISSING'}" for k, v in self.modules.items()),
            "optional modules: "
            + ", ".join(
                f"{k} yes" if v else f"{k} no (needed by {OPTIONAL_MODULES[k][1]})"
                for k, v in self.optional_modules.items()
            ),
            "RC-Astro models: "
            + ", ".join(
                f"{k} {'/'.join(v) if v else 'MISSING'}" for k, v in self.rcastro_models.items()
            ),
            f"RC-Astro settings file: {'present' if self.rcastro_settings_present else 'absent'}",
            "databases: " + ", ".join(f"{k} {p}/{n}" for k, (n, p) in self.databases.items()),
            "curves: "
            + ", ".join(f"{k!r} {'yes' if v else 'MISSING'}" for k, v in self.curves.items()),
        ]
        lines.append(
            f"builders not proven on PixInsight {self.version or '?'}: "
            + (", ".join(self.unproven) if self.unproven else "none")
        )
        lines += [f"PROBLEM: {p}" for p in self.problems]
        lines.append(f"doctor: {'OK' if self.ok else 'PROBLEMS'} ({len(self.problems)} problems)")
        return "\n".join(lines)


def _names_in(xspd: Path) -> set[str]:
    """The filter and white-reference names in a PixInsight spectrum library file."""
    try:
        text = xspd.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    return set(re.findall(r'<(?:Filter|WhiteRef)\s+name="([^"]*)"', text))


def verified_processes() -> dict[str, dict[str, str]]:
    """Process -> {"pixinsight": "<version>-<build>", "date", "measured"} from verified.json."""
    text = resources.files(__package__).joinpath("verified.json").read_text(encoding="utf-8")
    return dict(json.loads(text)["processes"])


def unproven_processes(version: str | None) -> tuple[str, ...]:
    """The builders' processes with no proof recorded on ``version`` (e.g. "1.9.5"); the
    core build is known only at run time, so a proof on any build of the version counts."""
    proven = verified_processes()
    return tuple(
        p
        for p in PROCESSES
        if version is None or str(proven.get(p, {}).get("pixinsight", "")).split("-")[0] != version
    )


def doctor(config: Config) -> DoctorReport:
    """Check the configured PixInsight, its modules, the RC-Astro models and settings file,
    the catalogue files and the configured curve names."""
    problems: list[str] = []
    version, build = _bundle_version(config, problems)
    modules, optional_modules = _modules(config, problems)
    models, settings_present = _rcastro(config, problems)
    databases = _databases(config, problems)
    curves = _curves(config, problems)
    return DoctorReport(
        app=config.pixinsight_app,
        version=version,
        build=build,
        modules=modules,
        optional_modules=optional_modules,
        rcastro_models=models,
        rcastro_settings_present=settings_present,
        databases=databases,
        curves=curves,
        problems=tuple(problems),
        unproven=unproven_processes(version),
    )


def _bundle_version(config: Config, problems: list[str]) -> tuple[str | None, str | None]:
    """(version, build) from the bundle's Info.plist; the executable must exist too."""
    app = config.pixinsight_app
    version = build = None
    try:
        with open(app / "Contents" / "Info.plist", "rb") as fh:
            info = plistlib.load(fh)
        version = info.get("CFBundleShortVersionString")
        build = info.get("CFBundleVersion")
    except (OSError, plistlib.InvalidFileException) as exc:
        problems.append(f"cannot read {app.name}/Contents/Info.plist: {exc.__class__.__name__}")
    if not config.executable.is_file():
        problems.append(f"PixInsight executable missing: {config.executable}")
    return version, build


def _modules(config: Config, problems: list[str]) -> tuple[dict[str, bool], dict[str, bool]]:
    """(required module -> found, optional module -> found); a module is found when its
    library is in one of the installation's module folders. Only a missing required module
    is a problem."""
    folders = [config.install_dir / name for name in MODULE_FOLDERS]

    def found(name: str) -> bool:
        """Whether the module's library file is in a module folder."""
        return any((folder / f"{name}-pxm.dylib").is_file() for folder in folders)

    required = {**SHIPPED_MODULES, RCASTRO_MODULE: RCASTRO_MODELS}
    modules = {name: found(name) for name in required}
    problems += [
        f"module {name} missing ({', '.join(required[name])})"
        for name, ok in modules.items()
        if not ok
    ]
    return modules, {name: found(name) for name in OPTIONAL_MODULES}


def _rcastro(config: Config, problems: list[str]) -> tuple[dict[str, tuple[str, ...]], bool]:
    """(tool -> model packages found, whether the settings file exists); the settings file is
    only looked up, never opened."""
    models: dict[str, tuple[str, ...]] = {}
    for tool in RCASTRO_MODELS:
        found = tuple(sorted(p.name for p in config.rcastro_dir.glob(f"{tool}.*.mlpackage")))
        models[tool] = found
        if not found:
            problems.append(f"no {tool} model in the RC-Astro folder")
    settings_present = config.rcastro_settings.is_file()
    if not settings_present:
        problems.append(
            f"RC-Astro settings file {config.rcastro_settings.name} absent: sessions that run "
            f"{', '.join(RCASTRO_MODELS)} refuse to start until it exists (open one of them once "
            "in PixInsight to create it)"
        )
    return models, settings_present


def _databases(config: Config, problems: list[str]) -> dict[str, tuple[int, int]]:
    """Catalogue kind -> (files configured, files present)."""
    databases: dict[str, tuple[int, int]] = {}
    for kind, files in (
        ("Gaia DR3", config.gaia_dr3_files),
        ("Gaia DR3/SP", config.gaia_dr3sp_files),
        ("MARS", config.mars_files),
    ):
        present = [f for f in files if f.is_file()]
        databases[kind] = (len(files), len(present))
        if not files:
            problems.append(f"no {kind} files configured")
        for f in files:
            if not f.is_file():
                problems.append(f"{kind} file missing: {f}")
    return databases


def _curves(config: Config, problems: list[str]) -> dict[str, bool]:
    """Configured curve and white-reference name -> whether PixInsight's library has it."""
    library = config.install_dir / "library"
    filters = _names_in(library / "filters.xspd")
    whites = _names_in(library / "white-references.xspd")
    if not filters:
        problems.append(f"no filter curves readable in {library / 'filters.xspd'}")
    curves: dict[str, bool] = {}
    for name in [*config.filter_curves.values(), config.qe_curve]:
        curves[name] = name in filters
    curves[config.white_reference] = config.white_reference in whites
    problems += [f"curve not in the PixInsight library: {k!r}" for k, v in curves.items() if not v]
    return curves
