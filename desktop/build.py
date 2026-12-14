"""Build a self-contained, locally signed macOS test app."""
from pathlib import Path
import plistlib
import os
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ".local" / "desktop-0.5.0"
APP = OUT / "Origin Net Doctor.app"


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True, env={**os.environ, "PYINSTALLER_CONFIG_DIR": str(OUT / "cache")})


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--name", "ond-service",
        "--distpath", str(OUT / "backend"), "--workpath", str(OUT / "work"),
        "--specpath", str(OUT), "--paths", str(ROOT / "src"),
        "--add-data", f"{ROOT / 'src/origin_net_doctor/web_dist'}:origin_net_doctor/web_dist",
        str(ROOT / "desktop/service.py"))
    contents = APP / "Contents"
    (contents / "MacOS").mkdir(parents=True, exist_ok=True)
    (contents / "Resources").mkdir(exist_ok=True)
    service_dir = contents / "Resources/service"
    if service_dir.exists():
        shutil.rmtree(service_dir)  # Generated bundle payload; never user evidence.
    shutil.copytree(OUT / "backend/ond-service", service_dir)
    run("swiftc", "-module-cache-path", str(OUT / "swift-cache"), str(ROOT / "desktop/Icon.swift"), "-o", str(OUT / "make-icon"))
    run(str(OUT / "make-icon"), str(OUT / "AppIcon.iconset"))
    run("iconutil", "-c", "icns", str(OUT / "AppIcon.iconset"), "-o", str(contents / "Resources/AppIcon.icns"))
    run("swiftc", "-module-cache-path", str(OUT / "swift-cache"),
        "-target", "arm64-apple-macosx12.0", str(ROOT / "desktop/App.swift"),
        "-o", str(contents / "MacOS/OriginNetDoctor"), "-framework", "Cocoa", "-framework", "WebKit")
    with (contents / "Info.plist").open("wb") as stream:
        plistlib.dump({"CFBundleExecutable": "OriginNetDoctor", "CFBundleIdentifier": "local.origin.netdoctor",
                      "CFBundleName": "Origin Net Doctor", "CFBundleIconFile": "AppIcon", "CFBundlePackageType": "APPL",
                      "CFBundleShortVersionString": "0.5.0", "CFBundleVersion": "5",
                      "LSMinimumSystemVersion": "12.0", "NSHighResolutionCapable": True,
                      "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True}}, stream)
    run("codesign", "--force", "--deep", "--sign", "-", str(APP))
    print(APP)


if __name__ == "__main__":
    main()
