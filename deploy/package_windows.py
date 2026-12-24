"""Assemble an unpacked Electron build and a relocatable Windows Python runtime."""

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DESKTOP = ROOT / "webapp/dist/win-unpacked"
GIT_ARCHIVE = "PortableGit-2.56.1.2-64-bit.7z.exe"
GIT_URL = f"https://github.com/git-for-windows/git/releases/download/v2.56.1.windows.2/{GIT_ARCHIVE}"
GIT_SHA256 = "61c3b2828a05e801c8b0f70abfd6df3d8af8c25dfd117d96aadb28f6f326f391"
DIRECTORIES = ("assets", "bin", "module", "tasks", "deploy/Windows", "deploy/git_over_cdn")
FILES = (
    ".gitattributes", ".gitmodules",
    "LICENSE", "aes.py", "src.py", "gui.py", "installer.py", "deploy/installer.py",
    "deploy/set.py", "community/aio.py", "config/template.json", "data/redeem_codes.json",
    "requirements.txt", "uv.lock", "pyproject.toml",
)


def copy_backend(target, branch):
    # A local checkout may contain account configuration, captured images, and credentials.
    # In CI the source tree is itself a git archive transferred to the Windows builder.
    if (ROOT / ".git").exists():
        paths = subprocess.check_output(["git", "ls-files", "-z", "--", *DIRECTORIES], cwd=ROOT)
        # Include runtime modules when testing a change before its first commit.
        paths += subprocess.check_output(
            ["git", "ls-files", "-z", "--others", "--exclude-standard", "--",
             ":(glob)module/**/*.py", ":(glob)tasks/**/*.py", "deploy/Windows/portable.py"], cwd=ROOT)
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
        "Repository": "cn" if branch == "master" else "global", "Branch": branch,
        "GitExecutable": "./toolkit/Git/cmd/git.exe", "AutoUpdate": "true",
        "InstallDependencies": "false", "AppAsarUpdate": "false",
        "ReplaceAdb": "false", "AutoConnect": "false",
        "EnableReload": "true", "CheckUpdateInterval": "5", "AutoRestartTime": "null",
        "WebuiHost": "127.0.0.1",
    }
    for key, value in options.items():
        template, count = re.subn(rf"(?m)^([ ]+{key}:).*?$", rf"\g<1> {value}", template)
        if count != 1:
            raise ValueError(f"Expected one {key} setting in the deployment template, found {count}")
    # Both the desktop and Python entry points initialize missing settings from a template.
    # Shipping the live config would overwrite user settings on the next extraction.
    (target / "toolkit/deploy.template.yaml").write_text(template, encoding="utf-8")


def bootstrap(base, wheels):
    from alas_archive import BUNDLED
    from alas_stage import bundled_inputs
    source = base / "Lib/ensurepip/_bundled"
    for raw in bundled_inputs(source, BUNDLED):
        with ZipFile(io.BytesIO(raw)) as archive:
            if 'pip/_vendor/vendor.txt' in archive.namelist():
                from alas_archive import LAUNCHERS, SITE, check_launcher
                if b'distlib==0.3.6' not in archive.read('pip/_vendor/vendor.txt').splitlines():
                    raise ValueError('Unexpected pip vendor version')
                for path in LAUNCHERS:
                    check_launcher(path, archive.read(path.removeprefix(SITE)))
            for name in archive.namelist():
                dest = wheels / name
                if dest.exists() or not dest.resolve().is_relative_to(wheels.resolve()):
                    raise ValueError("Unsafe bootstrap member")
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as output:
                    output.write(archive.read(name))


def install_python(runtime, work, alas=False):
    # The uv-managed standalone interpreter can be moved. A venv instead refers to
    # its build machine's interpreter; its Scripts/python.exe cannot be shipped alone.
    base = Path(sys.base_prefix)
    for file in ["python.exe", "pythonw.exe", "LICENSE.txt", *(p.name for p in base.glob("*.dll"))]:
        shutil.copyfile(base / file, runtime / file)
    ignore = shutil.ignore_patterns("site-packages", "__pycache__", "*.pyc", "EXTERNALLY-MANAGED")

    def ignore_build_inputs(folder, names):
        ignored = ignore(folder, names)
        if alas and Path(folder) == base / "Lib/ensurepip/_bundled":
            from alas_archive import BUNDLED
            ignored.update(BUNDLED)
        return ignored

    for folder in ("Lib", "DLLs", "tcl"):
        # uv owns the build interpreter. The copied interpreter is managed by this package.
        shutil.copytree(base / folder, runtime / folder, ignore=ignore_build_inputs)
    requirements = work / "runtime-requirements.txt"
    subprocess.run(["uv", "export", "--locked", "--no-dev", "--no-emit-project", "--no-header",
                    "--no-annotate", "--output-file", str(requirements)], cwd=ROOT,
                   check=True, stdout=subprocess.DEVNULL)
    # Stage wheels outside the final tree. Generated launchers and bytecode
    # contain absolute paths even when their member names look portable.
    def install(target):
        subprocess.run(["uv", "pip", "install", "--python", str(runtime / "python.exe"),
                        "--target", str(target), "--link-mode", "copy",
                        "--require-hashes", "--requirements", str(requirements)], cwd=ROOT, check=True)

    # Bootstrap pip from the interpreter's bundled wheel without generating
    # site-specific console scripts. The supported entry is python -m pip.
    if alas:
        from alas_stage import install_into, inventory
        wheels, stamp = install_into(work, install)
        inventory(wheels, stamp, bootstrap=False)
        bootstrap(base, wheels)
    else:
        wheels = work / "wheel-stage"
        install(wheels)
        for name in ("pip", "setuptools"):
            if not (wheels / name).exists():
                wheel, = (runtime / "Lib/ensurepip/_bundled").glob(f"{name}-*.whl")
                with ZipFile(wheel) as archive:
                    archive.extractall(wheels)
    from alas_archive import excluded
    files = inventory(wheels, stamp, bootstrap=True).values() if alas else wheels.rglob("*")
    for file in files:
        if file.is_file():
            relative = Path("Lib/site-packages") / file.relative_to(wheels)
            if not excluded("toolkit/" + relative.as_posix()):
                destination = runtime / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(file, destination)
    shutil.copyfile(Path(shutil.which("uv")).resolve(), runtime / "uv.exe")


def install_git(runtime, offline=False):
    default = Path(os.environ.get("LOCALAPPDATA", ROOT / "build")) / "AutoEpicSeven/build-cache"
    cache = Path(os.environ.get("AES_BUILD_CACHE", default))
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / GIT_ARCHIVE
    if not archive.exists():
        if offline:
            raise FileNotFoundError("Missing pinned PortableGit input")
        with urllib.request.urlopen(GIT_URL, timeout=120) as response:
            payload = response.read()
        if hashlib.sha256(payload).hexdigest() != GIT_SHA256:
            raise ValueError("PortableGit download checksum mismatch")
        archive.write_bytes(payload)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != GIT_SHA256:
        raise ValueError(f"PortableGit cache checksum mismatch: {archive}")
    # Use the extractor already pinned by electron-builder.
    extractor = ROOT / "webapp/node_modules/7zip-bin/win/x64/7za.exe"
    if offline and (not extractor.resolve().is_relative_to((ROOT / 'webapp/node_modules').resolve())
                    or hashlib.sha256(extractor.read_bytes()).hexdigest() !=
                    '8117e40ee7f824f63373a4f5625bb62749f69159d0c449b3ce2f35aad3b83549'):
        raise ValueError("Unexpected PortableGit extractor")
    subprocess.run([str(extractor), "x", "-bd", "-bb0", f"-o{runtime / 'Git'}", str(archive)], check=True)
    git = runtime / "Git/cmd/git.exe"
    if offline and (not git.resolve().is_relative_to(runtime.resolve()) or
                    hashlib.sha256(git.read_bytes()).hexdigest() !=
                    'eb67dcd0f977339831558d5cbd0e8896c3b3b78eef50f707df403830e2c6e696'):
        raise ValueError("Unexpected PortableGit executable")
    version = subprocess.check_output([str(git), "--version"], text=True).strip()
    if version != "git version 2.56.1.windows.2":
        raise ValueError(f"Unexpected PortableGit version: {version}")


def seed_update(runtime, branch):
    seed = runtime / "portable.pack"
    if (ROOT / ".git").exists():
        def git(*args):
            return subprocess.check_output(["git", *args], cwd=ROOT)

        commit = git("rev-parse", "HEAD").decode().strip()
        branch = branch or git("branch", "--show-current").decode().strip()
        objects = git("rev-list", "--objects", "--no-object-names", "--filter=blob:none", "-1", commit)
        with seed.open("xb") as output:
            subprocess.run(["git", "pack-objects", "--stdout"], input=objects, stdout=output, cwd=ROOT, check=True)
    else:
        commit, ref = (ROOT / "portable.ref").read_text(encoding="utf-8").splitlines()
        if branch and branch != ref:
            raise ValueError("Update branch does not match the exported source")
        branch = ref
        shutil.copyfile(ROOT / "portable.pack", seed)
    if not re.fullmatch("[0-9a-f]{40}", commit) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./-]*", branch):
        raise ValueError("Invalid build commit or update branch. Specify -UpdateBranch for a detached checkout.")
    subprocess.run([str(runtime / "Git/cmd/git.exe"), "check-ref-format", "--branch", branch], check=True)
    metadata = {"commit": commit, "branch": branch, "directories": DIRECTORIES, "files": FILES}
    (runtime / "portable.json").write_text(json.dumps(metadata), encoding="utf-8")
    return branch


def verify_backend(bundle):
    # Use the packaged interpreter, not uv or the build checkout. This exercises the
    # native wheels, the project's device compatibility shim, and the actual GUI factory.
    probe = """
import sys
from pathlib import Path
assert Path(sys.prefix).samefile('toolkit'), sys.prefix
import av, cv2, pponnxcr
from deploy.Windows.portable import PortableUpdate
from deploy.Windows.config import DeployConfig
portable = PortableUpdate(DeployConfig())
portable.initialize()
assert portable.head() == portable.metadata["commit"]
assert portable.git.samefile(portable.config.git)
assert portable.config.AutoUpdate and portable.config.EnableReload
assert not portable.config.ReplaceAdb and not portable.config.AutoConnect
assert portable.run("ls-files", "-t", "--", "gui.py", offline=True).startswith(b"H ")
if portable.run("diff", "--name-only", "HEAD", "--", offline=True):
    if sys.argv[1] == "release":
        raise RuntimeError("The shipped backend differs from the build commit")
    print("Local preview contains edits. Automatic updates will preserve them and stop before merge.")
from importlib.util import find_spec
assert Path(find_spec("pip").origin).resolve().is_relative_to(Path("toolkit").resolve())
assert not Path("tests").exists()
from starlette.testclient import TestClient
from module.device.device import Device
from module.webui.app import app
from unittest.mock import patch
models = Path(pponnxcr.__file__).parent / 'model'
assert any(models.rglob('*.onnx')), models
# Exercise normal startup without fetching the live branch during packaging.
with patch.object(PortableUpdate, "target", PortableUpdate.head), TestClient(app()) as client:
    response = client.get('/')
    assert response.status_code == 200 and 'pywebio' in response.text.lower()
"""
    kind = "preview" if (ROOT / ".git").exists() else "release"
    subprocess.run([str(bundle / "toolkit/python.exe"), "-E", "-s", "-B", "-c", probe, kind],
                   cwd=bundle, check=True, timeout=300)
    subprocess.run([str(bundle / "toolkit/uv.exe"), "--version"], cwd=bundle, check=True, timeout=20)
    subprocess.run([str(bundle / "toolkit/python.exe"), "-I", "-B", "-m", "pip", "--version"],
                   cwd=bundle, check=True, timeout=30)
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


def package(output, shell=DEFAULT_DESKTOP, branch=None, *, alas_release=False):
    # The official entry runs with -I, so the script directory is not on sys.path.
    sys.path.insert(0, str(ROOT / "deploy"))
    from alas_archive import excluded, validate
    if sys.platform != "win32" or sys.version_info[:3] != (3, 10, 19) or struct.calcsize("P") != 8:
        raise RuntimeError("Use deploy/package_windows.ps1 with the pinned Windows x64 interpreter")
    if alas_release:
        from alas_archive import check_sources
        branch = "master"
        check_sources(os.environ.get("UV_FIND_LINKS"), os.environ.get("AES_ALAS_ORIGINALS"),
                      os.environ.get("AES_BUILD_CACHE"), (ROOT / "uv.lock").read_text(encoding="utf-8"))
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
    bundle = work / ("AES-alas" if alas_release else "AutoEpicSeven")
    bundle.mkdir()
    runtime = bundle / "toolkit"
    runtime.mkdir()
    install_git(runtime, offline=alas_release)
    branch = seed_update(runtime, branch)
    copy_backend(bundle, branch)
    shutil.copytree(shell, bundle / "desktop")
    install_python(runtime, work, alas_release)
    (bundle / "AutoEpicSeven.cmd").write_text(
        '@echo off\nsetlocal\ncd /d "%~dp0" || exit /b 1\n'
        'set "PYTHONHOME="\nset "PYTHONPATH="\nset "PYTHONNOUSERSITE=1"\n'
        f'start "" "desktop\\{executables[0].name}"\n',
        encoding="ascii",
    )
    # Smoke checks may create logs or migrate config. Archive the pristine distribution
    # first and publish it only after its backend and bundled adb pass.
    candidate = work / archive.name
    if alas_release:
        from alas_archive import check_inputs, write_notices
        write_notices(ROOT, bundle)
        roots = (ROOT, work, output, sys.base_prefix, os.environ.get("AES_ALAS_WORK_ROOT", ROOT))
        check_inputs(bundle, roots)
    with ZipFile(candidate, "x", compression=ZIP_DEFLATED, compresslevel=3) as zip_file:
        for path in sorted(bundle.rglob("*")):
            if path.is_file() and not excluded(path.relative_to(bundle).as_posix(), alas_release):
                zip_file.write(path, path.relative_to(work))
    if alas_release:
        commit = json.loads((runtime / "portable.json").read_bytes())["commit"]
        validate(candidate, roots, commit)
    verify_desktop(bundle / "desktop" / executables[0].name)
    verify_backend(bundle)
    candidate.rename(archive)
    print(archive)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_directory", type=Path)
    parser.add_argument("--desktop-directory", type=Path, default=DEFAULT_DESKTOP)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--update-branch")
    mode.add_argument("--alas-release", action="store_true")
    arguments = parser.parse_args()
    package(arguments.output_directory.resolve(), arguments.desktop_directory.resolve(), arguments.update_branch,
            alas_release=arguments.alas_release)
