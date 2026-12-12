"""Assemble an unpacked Electron build and a relocatable Windows Python runtime."""

import argparse
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DESKTOP = ROOT / "webapp/dist/win-unpacked"
DIRECTORIES = ("assets", "bin", "module", "tasks", "deploy/Windows", "deploy/git_over_cdn")
FILES = (
    "LICENSE", "aes.py", "src.py", "gui.py", "installer.py", "deploy/installer.py",
    "deploy/set.py", "community/aio.py", "config/template.json", "data/redeem_codes.json",
    "requirements.txt", "uv.lock", "pyproject.toml",
)


def copy_backend(target):
    # A local checkout may contain account configuration, captured images, and credentials.
    # In CI the source tree is itself a git archive transferred to the Windows builder.
    if (ROOT / ".git").exists():
        paths = subprocess.check_output(["git", "ls-files", "-z", "--", *DIRECTORIES], cwd=ROOT)
        # Include new runtime modules when locally testing a change before its first commit.
        paths += subprocess.check_output(
            ["git", "ls-files", "-z", "--others", "--exclude-standard", "--",
             ":(glob)module/**/*.py", ":(glob)tasks/**/*.py"], cwd=ROOT)
        sources = [ROOT / name.decode() for name in paths.split(b"\0") if name]
    else:
        sources = [p for folder in DIRECTORIES for p in (ROOT / folder).rglob("*")
                   if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"]
    for path in [*sources, *(ROOT / file for file in FILES)]:
        relative = path.relative_to(ROOT)
        parts = (part.casefold() for part in relative.parts)
        if any(part in {".env", ".git", ".git-home", "git-home"} or part.startswith(".env.") for part in parts):
            continue
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)

    # The legacy deploy reader uses a line-oriented YAML parser. Preserve the template layout.
    template = (ROOT / "config/deploy.template-cn.yaml").read_text(encoding="utf-8")
    options = {
        "AutoUpdate": "false", "InstallDependencies": "false", "AppAsarUpdate": "false",
        "EnableReload": "false", "CheckUpdateInterval": "0", "AutoRestartTime": "null",
        "WebuiHost": "127.0.0.1",
    }
    for key, value in options.items():
        template, count = re.subn(rf"(?m)^([ ]+{key}:).*?$", rf"\g<1> {value}", template)
        if count != 1:
            raise ValueError(f"Expected one {key} setting in the deployment template, found {count}")
    # Both the desktop and Python entry points initialize missing settings from a template.
    # Shipping the live config would overwrite user settings on the next extraction.
    for filename in ("config/deploy.template.yaml", "deploy/Windows/template.yaml"):
        (target / filename).write_text(template, encoding="utf-8")


def install_python(runtime, work):
    # The uv-managed standalone interpreter can be moved. A venv instead refers to
    # its build machine's interpreter; its Scripts/python.exe cannot be shipped alone.
    base = Path(sys.base_prefix)
    runtime.mkdir()
    for file in ["python.exe", "pythonw.exe", "LICENSE.txt", *(p.name for p in base.glob("*.dll"))]:
        shutil.copyfile(base / file, runtime / file)
    for folder in ("Lib", "DLLs", "tcl"):
        shutil.copytree(base / folder, runtime / folder,
                        ignore=shutil.ignore_patterns("site-packages", "__pycache__", "*.pyc"))
    requirements = work / "runtime-requirements.txt"
    subprocess.run(["uv", "export", "--locked", "--no-dev", "--no-emit-project", "--no-header",
                    "--no-annotate", "--output-file", str(requirements)], cwd=ROOT,
                   check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["uv", "pip", "install", "--python", str(runtime / "python.exe"),
                    "--target", str(runtime / "Lib/site-packages"), "--link-mode", "copy",
                    "--require-hashes", "--requirements", str(requirements)], cwd=ROOT, check=True)


def verify_backend(bundle):
    # Use the packaged interpreter, not uv or the build checkout. This exercises the
    # native wheels, the project's device compatibility shim, and the actual GUI factory.
    probe = """
import sys
from pathlib import Path
assert Path(sys.prefix).samefile('toolkit'), sys.prefix
import av, cv2, pponnxcr
from starlette.testclient import TestClient
from module.device.device import Device
from module.webui.app import app
models = Path(pponnxcr.__file__).parent / 'model'
assert any(models.rglob('*.onnx')), models
with TestClient(app()) as client:
    response = client.get('/')
    assert response.status_code == 200 and 'pywebio' in response.text.lower()
"""
    subprocess.run([str(bundle / "toolkit/python.exe"), "-E", "-s", "-B", "-c", probe],
                   cwd=bundle, check=True, timeout=90)
    adb = bundle / "toolkit/Lib/site-packages/adbutils/binaries/adb.exe"
    subprocess.run([str(adb), "version"], cwd=bundle, check=True, timeout=20)


def verify_desktop(executable):
    # Electron's patched file API resolves real imports from the asar archive without a window.
    probe = """
const fs = require('fs');
const path = require('path');
const assert = require('assert/strict');
const archive = path.join(path.dirname(process.execPath), 'resources', 'app.asar');
const metadata = JSON.parse(fs.readFileSync(path.join(archive, 'package.json'), 'utf8'));
for (const file of [metadata.main, 'packages/preload/dist/index.cjs', 'packages/renderer/dist/index.html']) {
    assert.ok(fs.statSync(path.join(archive, file)).size, file);
}
const load = require('module').createRequire(path.join(archive, metadata.main));
for (const name of ['python-shell', 'tree-kill', 'fs-extra', 'mustache', 'yaml', 'dayjs', 'fast-glob', 'electron-log']) {
    const entry = load.resolve(name);
    assert.ok(entry.startsWith(archive + path.sep) || entry.startsWith(archive + '.unpacked' + path.sep), name);
    if (name !== 'electron-log') load(name);
}
"""
    subprocess.run([str(executable), "-e", probe], cwd=executable.parent, check=True, timeout=60,
                   env={**os.environ, "ELECTRON_RUN_AS_NODE": "1"})


def package(output, shell=DEFAULT_DESKTOP):
    if sys.platform != "win32" or sys.version_info[:3] != (3, 10, 19) or struct.calcsize("P") != 8:
        raise RuntimeError("Use deploy/package_windows.ps1 with the pinned Windows x64 interpreter")
    # electron-builder names its binary after the product, and also ships helper executables.
    executables = [p for p in shell.glob("*.exe") if p.name.lower() not in
                   {"chrome_crashpad_handler.exe", "elevate.exe"}]
    asar = shell / "resources/app.asar"
    if len(executables) != 1 or not asar.is_file() or not asar.stat().st_size:
        raise FileNotFoundError(f"Build the Windows desktop shell first: {shell}")

    output.mkdir(parents=True, exist_ok=True)
    archive = output / "AutoEpicSeven-Windows-x64.zip"
    if archive.exists():
        raise FileExistsError(archive)
    work = Path(tempfile.mkdtemp(prefix="build-", dir=output))
    bundle = work / "AutoEpicSeven"
    bundle.mkdir()
    copy_backend(bundle)
    shutil.copytree(shell, bundle / "desktop")
    install_python(bundle / "toolkit", work)
    (bundle / "AutoEpicSeven.cmd").write_text(
        '@echo off\nsetlocal\ncd /d "%~dp0" || exit /b 1\n'
        'set "PYTHONHOME="\nset "PYTHONPATH="\nset "PYTHONNOUSERSITE=1"\n'
        f'start "" "desktop\\{executables[0].name}" --relaunch\n',
        encoding="ascii",
    )
    # Smoke checks may create logs or migrate config. Archive the pristine distribution
    # first and publish it only after its backend and bundled adb pass.
    candidate = work / archive.name
    with ZipFile(candidate, "x", compression=ZIP_DEFLATED, compresslevel=3) as zip_file:
        for path in sorted(bundle.rglob("*")):
            if path.is_file():
                zip_file.write(path, path.relative_to(work))
    verify_desktop(bundle / "desktop" / executables[0].name)
    verify_backend(bundle)
    candidate.rename(archive)
    print(archive)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_directory", type=Path)
    parser.add_argument("--desktop-directory", type=Path, default=DEFAULT_DESKTOP)
    arguments = parser.parse_args()
    package(arguments.output_directory.resolve(), arguments.desktop_directory.resolve())
