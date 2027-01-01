#!/usr/bin/env python3
"""Release checks for the git2-rs fork's two packages, which share one tag.

The tag's version is gwz-git2's. gwz-libgit2-sys keeps its own version (0.18.10+1.9.7)
and is published first, from the same tag; gwz-git2 asks for it exactly. Gearu checks
its candidate before committing it, and `cargo package` refuses uncommitted files, so
packaging is the exact stage (`--exact`), run on the release commit.

A version that crates.io has must hold the sources that are here, or the release would
skip it and publish nothing of what changed: a changed package needs a new version. The
exact stage compares them, once it has made the packages.

The vendored libgit2 must be the pinned commit. Changing the pin is a decision of
its own: edit PINNED_LIBGIT2 with it.
"""
import argparse
import io
import json
import subprocess
import sys
import tarfile
import tomllib
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

PINNED_LIBGIT2 = "48aba9732044a47cdf925a56a158985989804480"
SUBMODULE = "libgit2-sys/libgit2"
API_MANIFEST = "Cargo.toml"
SYS_MANIFEST = "libgit2-sys/Cargo.toml"
SYS_PACKAGE = "gwz-libgit2-sys"
API_PACKAGE = "gwz-git2"
DOWNLOADS = "https://static.crates.io/crates"
# What cargo writes, each version of it in its way. `Cargo.toml.orig` is the manifest as written.
NOT_SOURCE = {".cargo_vcs_info.json", "Cargo.lock", "Cargo.toml"}


def load(root, relative):
    with (root / relative).open("rb") as source:
        return tomllib.load(source)


def api_version(root):
    return load(root, API_MANIFEST)["package"]["version"]


def read_gitlink(root):
    """The libgit2 commit that HEAD's tree records for the submodule path."""
    result = subprocess.run(
        ["git", "ls-tree", "HEAD", SUBMODULE],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    fields = result.stdout.split()
    if len(fields) < 3 or fields[0] != "160000":
        return ""
    return fields[2]


def problems(root, version, gitlink=read_gitlink):
    found = []
    api = load(root, API_MANIFEST)
    sys_manifest = load(root, SYS_MANIFEST)
    for manifest, expected in ((api, API_PACKAGE), (sys_manifest, SYS_PACKAGE)):
        package = manifest["package"]
        if package["name"] != expected:
            found.append(f"package {package['name']!r} where {expected!r} is expected")
        if package.get("publish") is False:
            found.append(f"{package['name']} still has publish = false")
    if api["package"]["version"] != version:
        found.append("the requested version is not gwz-git2's Cargo version")
    requirement = api["dependencies"]["libgit2-sys"]["version"]
    sys_version = sys_manifest["package"]["version"].split("+")[0]
    if requirement != f"={sys_version}":
        found.append(f"gwz-git2 requires {requirement} but {SYS_PACKAGE} is {sys_version}")
    if gitlink(root) != PINNED_LIBGIT2:
        found.append(f"the vendored libgit2 is not the pinned commit {PINNED_LIBGIT2}")
    return found


def fetch(name, version):
    """The package that crates.io has, or None."""
    url = f"{DOWNLOADS}/{name}/{name}-{quote(version)}.crate"
    request = urllib.request.Request(url, headers={"User-Agent": "gwz-git2-release"})
    try:
        with urllib.request.urlopen(request, timeout=60) as answer:
            return answer.read()
    except urllib.error.HTTPError as error:
        if error.code in (403, 404):
            return None
        raise


def source(package):
    with tarfile.open(fileobj=io.BytesIO(package), mode="r:gz") as archive:
        files = {file.name.split("/", 1)[1]: archive.extractfile(file).read() for file in archive if file.isfile()}
    return {name: text for name, text in files.items() if name not in NOT_SOURCE}


def changed(root, fetch=fetch):
    """The packages, made by the exact stage, whose version crates.io has with other sources."""
    command = ["cargo", "metadata", "--no-deps", "--locked", "--format-version", "1"]
    metadata = json.loads(subprocess.check_output(command, cwd=root))
    folder = Path(metadata["target_directory"]) / "package"
    found = []
    for manifest in (SYS_MANIFEST, API_MANIFEST):
        package = load(root, manifest)["package"]
        name, version = package["name"], package["version"]
        here, there = (folder / f"{name}-{version}.crate").read_bytes(), fetch(name, version)
        if there is not None and source(here) != source(there):
            found.append(f"crates.io has {name} {version} with other sources; it needs a new version")
    return found


def gates(exact):
    """Each gate's command, in order."""
    checkout = ["git", "submodule", "update", "--init", SUBMODULE]
    if exact:
        return [
            checkout,
            ["cargo", "publish", "--dry-run", "--locked", "-p", SYS_PACKAGE, "-p", API_PACKAGE],
            # The dry run keeps what it makes to itself. This writes the packages that are compared,
            # also over older ones.
            ["cargo", "package", "--no-verify", "--locked", "-p", SYS_PACKAGE, "-p", API_PACKAGE],
        ]
    return [checkout, ["cargo", "test", "--locked"]]


def refused(found):
    for message in found:
        print(f"release refused: {message}", file=sys.stderr)
    return bool(found)


def check(root, version, run=subprocess.run, exact=False, gitlink=read_gitlink, changed=changed):
    if refused(problems(root, version, gitlink)):
        return 1
    for command in gates(exact):
        result = run(command, cwd=root, check=False)
        if result.returncode != 0:
            return result.returncode
    return int(exact and refused(changed(root)))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--version", required=True)
    parser.add_argument("--exact", action="store_true", help="the release commit's stage: dry-run both packages")
    args = parser.parse_args()
    return check(Path(__file__).resolve().parents[1], args.version, exact=args.exact)


if __name__ == "__main__":
    raise SystemExit(main())
