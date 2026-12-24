"""Export one committed Windows release, with no local configuration or test fixtures."""

import argparse
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Installed v0.0.1 packages can only fast-forward from this release.
BASE = "06728947d1667404ba27e67c8b6fa62e2ec34771"
BRANCH = "master"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def plan(ref, commit):
    if not re.fullmatch("[a-f0-9]{40}", commit) or commit != git("rev-parse", "HEAD").decode().strip():
        raise ValueError("Checkout does not match build commit")
    version = json.loads(git("show", f"{commit}:webapp/package.json"))["version"]
    tag = f"AES-alas-v{version}"
    if not re.fullmatch(r"\d+\.\d+\.\d+", version) or ref not in (f"refs/heads/{BRANCH}", f"refs/tags/{tag}"):
        raise ValueError("Expected master or the exact ALAS desktop version tag")
    git("merge-base", "--is-ancestor", BASE, commit)
    return tag


def verify_source(ref, commit, event_sha):
    # A push can report the annotated tag object or its peeled commit. Check
    # both against the actual ref before exporting anything on the runner.
    if not re.fullmatch("[0-9a-f]{40}", event_sha):
        raise ValueError("Invalid event object")
    raw = git("rev-parse", "--verify", ref).decode().strip()
    peeled = git("rev-parse", "--verify", f"{ref}^{{commit}}").decode().strip()
    if event_sha not in (raw, peeled) or peeled != commit:
        raise ValueError("Event ref or tag target differs from checkout")
    branch = f"refs/heads/{BRANCH}"
    public = git("ls-remote", "https://github.com/Rea1-ms/AutoEpicSeven.git",
                 branch, ref, f"{ref}^{{}}").decode().splitlines()
    refs = {key: oid for oid, key in (line.split() for line in public)}
    if refs.get(branch) != commit or ref not in refs or refs.get(f"{ref}^{{}}", refs[ref]) != commit:
        raise ValueError("Public update branch or release tag differs from checkout")


def export(ref, commit, output, event_sha=None, local_preview=False):
    tag = plan(ref, commit)
    if event_sha is not None:
        verify_source(ref, commit, event_sha)
    elif output is not None and not local_preview:
        raise ValueError("Specify --event-sha or --local-preview")
    print(f"{ref} {commit} -> {tag}-Windows-x64.zip ({BRANCH})")
    if output is None:
        return
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    objects = git("rev-list", "--objects", "--no-object-names", "--filter=blob:none", "-1", commit)
    with (output / "portable.pack").open("xb") as stream:
        subprocess.run(["git", "pack-objects", "--stdout"], input=objects, stdout=stream, cwd=ROOT, check=True)
    (output / "portable.ref").write_bytes(f"{commit}\n{BRANCH}\n".encode())
    git("archive", "--format=tar.gz", f"--output={output / 'source.tar.gz'}",
        f"--add-file={output / 'portable.pack'}", f"--add-file={output / 'portable.ref'}", commit, "--",
        "assets", "bin", "module", "tasks", "deploy", "webapp", "LICENSE", ".gitattributes", ".gitmodules",
        "aes.py", "gui.py", "src.py", "installer.py", "community/aio.py", "data/redeem_codes.json",
        "config/template.json", "config/deploy.template-cn.yaml", "requirements.txt", "pyproject.toml", "uv.lock",
        ":(exclude)webapp/.env*", ":(exclude)webapp/.github")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ref")
    parser.add_argument("commit")
    parser.add_argument("--output", type=Path, help="Omit to validate only")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--event-sha", help="Check local trigger and public update source before CI export")
    mode.add_argument("--local-preview", action="store_true", help="Local offline snapshot, no publication")
    args = parser.parse_args()
    export(args.ref, args.commit, args.output, args.event_sha, args.local_preview)
