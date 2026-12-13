"""Build independently versioned plugin and Django release archives."""

import argparse
import hashlib
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build(component: str, version: str | None, output: Path) -> Path:
    """Create an allowlisted, reproducible component archive.

    Args:
        component: Either plugin or backend.
        version: The component version without a v prefix, or None to read it.
        output: Destination directory for the package and checksum.

    Returns:
        The generated archive path.

    Raises:
        ValueError: The supplied version differs from the source version.
    """
    if version is not None and not re.fullmatch(
        r"\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?", version
    ):
        raise ValueError("Use a semantic version without the v prefix")
    if component == "plugin":
        metadata = (ROOT / "metadata.yaml").read_text(encoding="utf-8")
        match = re.search(r"^version:\s*v?([^\s]+)", metadata, re.M)
        if not match:
            raise ValueError("Plugin metadata has no version")
        version = version or match[1]
        if match[1] != version:
            raise ValueError("Plugin version does not match metadata.yaml")
        files = {
            name: ROOT / name
            for name in [
                "main.py",
                "metadata.yaml",
                "_conf_schema.json",
                "requirements.txt",
                "LICENSE",
                "logo.png",
                "logo_prompt.txt",
            ]
        }
        files["README.md"] = ROOT / "docs/PLUGIN.md"
        for directory, pattern in [
            ("wows", "*.py"),
            ("ships", "*.json"),
            ("tests", "*.py"),
        ]:
            files.update(
                {
                    path.relative_to(ROOT).as_posix(): path
                    for path in (ROOT / directory).glob(pattern)
                }
            )
        files.update(
            {
                path.relative_to(ROOT).as_posix(): path
                for path in (ROOT / "assets/fonts").iterdir()
                if path.is_file()
            }
        )
        prefix = "astrbot_plugin_wows_random_ship"
        filename = f"astrbot_plugin_wows_randomship-v{version}.zip"
    elif component == "backend":
        base = ROOT / "django_backend"
        current_version = (base / "VERSION").read_text(encoding="utf-8").strip()
        version = version or current_version
        if current_version != version:
            raise ValueError("Backend version does not match django_backend/VERSION")
        files = {
            name: base / name
            for name in [
                "wows_callback_bridge.py",
                "README.md",
                "VERSION",
                "requirements.txt",
                "templates/wows/callback.html",
                "static/wows/logo.png",
            ]
        }
        files["LICENSE"] = ROOT / "LICENSE"
        prefix = "django_wows_callback"
        filename = f"django_wows_callback-v{version}.zip"
    else:
        raise ValueError("Unknown component")
    output.mkdir(parents=True, exist_ok=True)
    archive_path = output / filename
    with zipfile.ZipFile(
        archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as archive:
        for relative, source in sorted(files.items()):
            info = zipfile.ZipInfo(
                f"{prefix}/{relative}", date_time=(2026, 1, 1, 0, 0, 0)
            )
            info.create_system = 3
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            content = source.read_bytes()
            if source.suffix.lower() not in {".png", ".otf", ".ttf", ".ttc", ".woff2"}:
                content = content.replace(b"\r\n", b"\n")
            archive.writestr(info, content)
    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    archive_path.with_suffix(".zip.sha256").write_text(
        f"{digest}  {filename}\n", encoding="utf-8", newline="\n"
    )
    return archive_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--component", required=True, choices=["plugin", "backend"])
    parser.add_argument(
        "--version", help="Optional version check against the component source"
    )
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    arguments = parser.parse_args()
    print(build(arguments.component, arguments.version, arguments.output))
