"""Package the desktop app and command-line tool for this computer's OS and architecture."""

import argparse
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import sysconfig
from importlib.metadata import distribution
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
EXAMPLE = ROOT / "examples/orders.csv"
WEB = ROOT / "messy_data/web"
ASSETS = ("index.html", "style.css", "app.js", "logo.svg", "icons.svg")
GUI = "MessyData"
CLI = "messy-data"


def native_target():
    machine = platform.machine().lower()
    target = {
        ("Darwin", "arm64"): "macos-arm64",
        ("Windows", "amd64"): "windows-x64",
        ("Linux", "x86_64"): "linux-x64",
    }.get((platform.system(), machine))
    if not target or sys.maxsize <= 2**32:
        raise SystemExit(f"Unsupported host {platform.platform()} {machine}. "
                         "Use 64-bit Python on Windows x64, Linux x64 or an Apple silicon Mac.")
    return target


def archive_name(target):
    ext = ".tar.gz" if target == "linux-x64" else ".zip"
    return f"{GUI}-{target}{ext}"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_mac(bundle, cli):
    for path in (bundle, cli):
        binary = bundle / "Contents/MacOS" / GUI if path == bundle else cli
        arch = subprocess.check_output(["lipo", "-archs", binary], text=True).strip()
        if arch != "arm64":
            raise RuntimeError(f"{path.name} has architecture {arch}. Expected arm64.")
        subprocess.run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", path],
                       check=True)
        info = subprocess.check_output(["codesign", "-dvvv", path], stderr=subprocess.STDOUT,
                                       text=True)
        if "Signature=adhoc" not in info:
            raise RuntimeError(f"Missing ad hoc signature on {path.name}")
        print(f"{path.name}: {arch}, ad hoc signature verified", flush=True)


def include_notices(folder):
    shutil.copyfile(HERE / "README.txt", folder / "README.txt")
    licenses = folder / "licenses"
    licenses.mkdir()
    shutil.copyfile(HERE / "NOTICE.txt", licenses / "NOTICE.txt")
    for location in (sys.base_prefix, sysconfig.get_path("stdlib")):
        source = Path(location) / "LICENSE.txt"
        if source.is_file():
            shutil.copyfile(source, licenses / "Python.txt")
            break
    else:
        raise FileNotFoundError("Could not find LICENSE.txt in the Python installation.")
    for package, filename in (("PyInstaller", "COPYING.txt"), ("certifi", "LICENSE")):
        dist = distribution(package)
        source = next(f for f in dist.files if f.name == filename)
        shutil.copyfile(dist.locate_file(source), licenses / f"{package}.txt")


def build(target, output, temp):
    import certifi  # Only the PEM data is included in the executables.

    web = [WEB / name for name in ASSETS]
    sources = ["__init__", "__main__", "app", "fetch", "inputs", "feeds", "inventories"]
    required = [
        EXAMPLE, *web, HERE / "README.txt", HERE / "NOTICE.txt",
        HERE / "MessyData.icns", HERE / "MessyData.ico",
        *(ROOT / "messy_data" / f"{name}.py" for name in sources),
        *(HERE / f"{name}.py" for name in ("gui", "cli", "trust", "smoke", "browser_test")),
    ]
    for path in required:
        if not path.is_file() or not path.stat().st_size:
            raise SystemExit(f"Missing or empty file: {path.relative_to(ROOT)}")

    print(f"Building {target} with certifi {certifi.__version__}", flush=True)
    mac = target == "macos-arm64"
    dest = temp / "frozen"
    common = [
        sys.executable, "-B", "-m", "PyInstaller", "--noupx", "--paths", ROOT,
        "--exclude-module", "readline",  # Neither launcher runs an interactive Python shell.
        "--distpath", dest, "--runtime-hook", HERE / "trust.py",
        "--add-data", f"{certifi.where()}:.",
    ]
    if mac:
        common.extend(["--target-architecture", "arm64"])
    if mac or target == "windows-x64":
        common.extend(["--icon", HERE / ("MessyData.icns" if mac else "MessyData.ico")])
    gui = ["--windowed", "--add-data", f"{EXAMPLE}:examples"]
    for path in web:
        gui.extend(["--add-data", f"{path}:messy_data/web"])
    if mac:
        gui.extend(["--onedir", "--osx-bundle-identifier", "local.messydata.desktop"])
    else:
        gui.append("--onefile")
    for name, script, flags in [(GUI, "gui.py", gui), (CLI, "cli.py", ["--onefile", "--console"])]:
        subprocess.run(
            [*common, "--name", name, *flags, HERE / script], cwd=temp, check=True,
            env=dict(os.environ, PYINSTALLER_CONFIG_DIR=str(temp / "cache")),
        )

    folder = temp / f"{GUI}-{target}"
    folder.mkdir()
    exe = ".exe" if target == "windows-x64" else ""
    app = folder / (GUI + (".app" if mac else exe))
    cli = folder / (CLI + exe)
    (dest / app.name).rename(app)
    (dest / cli.name).rename(cli)
    (folder / "examples").mkdir()
    shutil.copyfile(EXAMPLE, folder / "examples" / EXAMPLE.name)
    include_notices(folder)

    archive = temp / archive_name(target)
    if mac:
        # PyInstaller signs embedded Mach-O files and the one-file CLI ad hoc.
        subprocess.run(["codesign", "--force", "--sign", "-", "--timestamp=none", app], check=True)
        verify_mac(app, cli)
        subprocess.run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", folder, archive],
                       check=True)
    else:
        fmt = "zip" if exe else "gztar"
        shutil.make_archive(str(folder), fmt, root_dir=temp, base_dir=folder.name)

    output.mkdir(parents=True, exist_ok=True)
    checksum = f"{digest(archive)}  {archive.name}\n"
    shutil.copyfile(archive, output / archive.name)
    (output / (archive.name + ".sha256")).write_text(checksum, encoding="ascii", newline="\n")
    print(checksum, end="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", default=native_target())
    parser.add_argument("--output", type=Path, default=Path("dist"))
    args = parser.parse_args()
    if args.target != native_target():
        parser.error(f"This host builds {native_target()}. Run the build on {args.target}.")
    with TemporaryDirectory(prefix="desktop-") as directory:
        build(args.target, args.output.resolve(), Path(directory))
