"""Package only the signed bundle, its quick start, portable pair helper and notices."""
from hashlib import sha256
from importlib.metadata import distribution
from pathlib import Path
import plistlib
import shutil
import subprocess
import sysconfig
import tempfile
import zipfile

from build import APP, ROOT


def notices():
    yield "Python runtime", Path(sysconfig.get_path("stdlib")) / "LICENSE.txt"
    for name in ("pyinstaller", "pydantic", "pydantic-core", "annotated-types", "typing-extensions",
                 "typing-inspection", "typer", "rich", "pygments", "markdown-it-py", "mdurl",
                 "shellingham", "annotated-doc", "setuptools"):
        dist = distribution(name)
        for item in dist.files:
            if ".dist-info" in item.parts[0] and item.name.lower().startswith(("license", "copying")):
                yield f"{name} {dist.version}", dist.locate_file(item)
    yield "Click", distribution("typer").locate_file("typer/_click/LICENSE.txt")
    for name in ("react", "react-dom", "lucide-react"):
        yield name, ROOT / "frontend/node_modules" / name / "LICENSE"
    yield "scheduler", (ROOT / "frontend/node_modules/react-dom").resolve().parent / "scheduler/LICENSE"


def main():
    subprocess.run(["codesign", "--verify", "--deep", "--strict", APP], check=True)
    info = plistlib.loads((APP / "Contents/Info.plist").read_bytes())
    version = info["CFBundleShortVersionString"]
    name = f"Origin-Net-Doctor-{version}-mac-arm64"
    output = ROOT / "dist"
    output.mkdir(exist_ok=True)
    folder = output / name
    archive = output / (name + ".zip")
    checksum = output / (archive.name + ".sha256")
    if any(path.exists() for path in (folder, archive, checksum)):
        raise SystemExit("Existing version found. Keep its files and build a new version.")
    with tempfile.TemporaryDirectory(dir=output) as stage:
        base = Path(stage) / name
        shutil.copytree(APP, base / APP.name, symlinks=True)
        shutil.copy2(ROOT / "docs/start.md", base / "开始使用.md")
        for name in ("LICENSE", "NOTICE", "plugin/origin-auto.js"):
            shutil.copy2(ROOT / name, base / Path(name).name)
        shutil.copy2(ROOT / "resilience/dual.py", base / "dual.py")
        shutil.copy2(ROOT / "resilience/README.md", base / "双线路说明.md")
        with (base / "THIRD-PARTY.txt").open("w") as stream:
            for label, license_file in notices():
                print(label, license_file.read_text(), sep="\n\n", end="\n\n", file=stream)
        package = Path(stage) / archive.name
        subprocess.run(["ditto", "-c", "-k", "--norsrc", "--noextattr", "--keepParent", base, package], check=True)
        with zipfile.ZipFile(package) as z:
            private = {"config.json", "workbench.json", "status.json", "session.json", ".env", ".DS_Store"}
            if z.testzip() or any(Path(f).name in private or f.endswith((".log", ".yaml", ".jsonl")) for f in z.namelist()):
                raise SystemExit("Archive failed integrity or private file check")
        base.rename(folder)
        package.rename(archive)
    checksum.write_text(f"{sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n")
    print(archive)


if __name__ == "__main__":
    main()
