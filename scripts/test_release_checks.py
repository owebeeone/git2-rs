"""Gearu's release check for the git2-rs fork's two packages, which share one tag.

The check refuses before any gate when a manifest still says publish = false, when
the tag's version is not gwz-git2's, when gwz-git2 asks for a different sys version
than the sys manifest carries, or when the vendored libgit2 is not the pinned
commit. Then it runs the gates in order and stops at the first that fails.
Packaging is the exact stage, on the release commit, because `cargo package`
refuses uncommitted files."""
import contextlib
import functools
import http.server
import io
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import threading
import unittest
import unittest.mock

import release_checks

PINNED = release_checks.PINNED_LIBGIT2


def repository(
    directory: str,
    version: str = "0.21.0",
    requirement: str = "=0.18.8",
    api_publish: str | None = None,
    sys_publish: str | None = None,
    sys_version: str = "0.18.8+1.9.7",
) -> Path:
    root = Path(directory)
    (root / "libgit2-sys").mkdir()
    api = (
        f'[package]\nname = "gwz-git2"\nversion = "{version}"\n'
        + (f"publish = {api_publish}\n" if api_publish else "")
        + f'\n[dependencies]\nlibgit2-sys = {{ package = "gwz-libgit2-sys", path = "libgit2-sys", version = "{requirement}" }}\n'
    )
    sys = f'[package]\nname = "gwz-libgit2-sys"\nversion = "{sys_version}"\n' + (
        f"publish = {sys_publish}\n" if sys_publish else ""
    )
    (root / "Cargo.toml").write_text(api)
    (root / "libgit2-sys" / "Cargo.toml").write_text(sys)
    return root


class Recorder:
    def __init__(self, failing: int | None = None):
        self.commands: list[list[str]] = []
        self.failing = failing

    def __call__(self, command, *, cwd, check):
        self.commands.append(command)
        code = 3 if len(self.commands) - 1 == self.failing else 0
        return subprocess.CompletedProcess(command, code)


def pinned(_root: Path) -> str:
    return PINNED


def moved(_root: Path) -> str:
    return "0" * 40


@contextlib.contextmanager
def empty_registry(directory: str):
    """The environment for a cargo that knows only a registry without packages, on this machine."""
    index = Path(directory) / "index"
    index.mkdir()
    (index / "config.json").write_text('{"dl": "http://127.0.0.1:1", "api": "http://127.0.0.1:1"}')

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=index))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    kept = {name: value for name, value in os.environ.items() if not name.startswith(("CARGO_", "GIT_"))}
    try:
        yield kept | {
            "CARGO_HOME": str(Path(directory) / "cargo"),
            "CARGO_REGISTRIES_EMPTY_INDEX": f"sparse+http://127.0.0.1:{server.server_port}/",
            "CARGO_REGISTRIES_EMPTY_TOKEN": "none",
            "RUSTUP_HOME": os.environ.get("RUSTUP_HOME", str(Path.home() / ".rustup")),
        }
    finally:
        server.shutdown()
        server.server_close()


class ReleaseCheckTests(unittest.TestCase):
    def refused(self, root: Path, version: str, gitlink=pinned) -> None:
        for exact in (False, True):
            run = Recorder()
            self.assertEqual(release_checks.check(root, version, run, exact=exact, gitlink=gitlink), 1)
            self.assertEqual(run.commands, [])

    def test_a_version_other_than_gwz_git2s_is_refused_in_both_stages(self):
        with tempfile.TemporaryDirectory() as directory:
            self.refused(repository(directory), "0.21.1")

    def test_publish_false_on_either_package_is_refused_in_both_stages(self):
        for api, sys in (("false", None), (None, "false")):
            with tempfile.TemporaryDirectory() as directory:
                self.refused(repository(directory, api_publish=api, sys_publish=sys), "0.21.0")

    def test_a_sys_requirement_that_the_sys_manifest_does_not_meet_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            self.refused(repository(directory, requirement="=0.18.9"), "0.21.0")

    def test_a_vendored_libgit2_other_than_the_pinned_commit_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            self.refused(repository(directory), "0.21.0", gitlink=moved)

    def test_the_candidate_stage_checks_out_libgit2_then_runs_the_tests(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Recorder()
            self.assertEqual(release_checks.check(repository(directory), "0.21.0", run, gitlink=pinned), 0)
        self.assertEqual(run.commands, [
            ["git", "submodule", "update", "--init", "libgit2-sys/libgit2"],
            ["cargo", "test", "--locked"],
        ])

    def test_the_exact_stage_dry_runs_both_packages_together(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Recorder()
            self.assertEqual(
                release_checks.check(
                    repository(directory), "0.21.0", run, exact=True, gitlink=pinned, changed=lambda _root: []
                ),
                0,
            )
        self.assertEqual(run.commands, [
            ["git", "submodule", "update", "--init", "libgit2-sys/libgit2"],
            ["cargo", "publish", "--dry-run", "--locked", "-p", "gwz-libgit2-sys", "-p", "gwz-git2"],
            ["cargo", "package", "--no-verify", "--locked", "-p", "gwz-libgit2-sys", "-p", "gwz-git2"],
        ])

    def test_the_exact_stages_own_commands_make_what_is_compared(self):
        with tempfile.TemporaryDirectory() as directory, empty_registry(directory) as registry:
            root = Path(directory) / "work"
            root.mkdir()
            repository(str(root))
            for manifest in ("Cargo.toml", "libgit2-sys/Cargo.toml"):
                text = (root / manifest).read_text().replace(
                    "[package]\n", '[package]\nedition = "2021"\nlicense = "MIT"\ndescription = "x"\n', 1
                )
                (root / manifest).write_text(text.replace('path = "libgit2-sys"', 'path = "libgit2-sys", registry = "empty"'))
            with (root / "Cargo.toml").open("a") as manifest:
                manifest.write('\n[workspace]\nmembers = ["libgit2-sys"]\n')
            for folder in ("src", "libgit2-sys/src"):
                (root / folder).mkdir()
                (root / folder / "lib.rs").write_text("")
            (root / ".gitignore").write_text("/target\n")

            def run(command, *, cwd, check=False):
                if command[:2] == ["git", "submodule"]:
                    return subprocess.CompletedProcess(command, 0)
                if command[1] in ("publish", "package"):
                    command = [*command, "--registry", "empty"]
                return subprocess.run(command, cwd=cwd, check=check, env=registry, capture_output=True)

            def commit():
                run(["git", "add", "-A"], cwd=root, check=True)
                person = ["-c", "user.name=t", "-c", "user.email=t@t"]
                run(["git", *person, "commit", "-q", "-m", "x"], cwd=root, check=True)

            def stage(there) -> int:
                def compared(root: Path) -> list[str]:
                    with unittest.mock.patch.dict(os.environ, registry, clear=True):
                        return release_checks.changed(root, lambda name, _version: there.get(name))

                return release_checks.check(root, "0.21.0", run, exact=True, gitlink=pinned, changed=compared)

            def made() -> dict[str, bytes]:
                names = (("gwz-git2", "0.21.0"), ("gwz-libgit2-sys", "0.18.8+1.9.7"))
                return {name: (root / f"target/package/{name}-{version}.crate").read_bytes() for name, version in names}

            run(["cargo", "generate-lockfile"], cwd=root, check=True)
            run(["git", "init", "-q"], cwd=root, check=True)
            commit()
            self.assertEqual(stage({}), 0, "crates.io has neither")
            published = made()
            self.assertEqual(stage(published), 0, "crates.io has the same")
            # The packages of the stage before are still there.
            (root / "libgit2-sys/src/lib.rs").write_text("// changed\n")
            commit()
            self.assertEqual(stage(published), 1, "crates.io has other sources")
            self.assertEqual(stage(made()), 0)

    def test_a_version_that_was_published_with_other_sources_is_refused_in_the_exact_stage(self):
        def other(_root: Path) -> list[str]:
            return ["other sources"]

        for exact, status in ((False, 0), (True, 1)):
            with tempfile.TemporaryDirectory() as directory:
                root = repository(directory)
                code = release_checks.check(root, "0.21.0", Recorder(), exact=exact, gitlink=pinned, changed=other)
            self.assertEqual(code, status)

    def test_a_package_is_compared_by_its_sources(self):
        def package(**files: str) -> bytes:
            made = io.BytesIO()
            with tarfile.open(fileobj=made, mode="w:gz") as archive:
                for name, text in files.items():
                    entry = tarfile.TarInfo(f"x-1/{name.replace('__', '.')}")
                    entry.size = len(text)
                    archive.addfile(entry, io.BytesIO(text.encode()))
            return made.getvalue()

        one = release_checks.source(package(build__rs="a", __cargo_vcs_info__json="1", Cargo__lock="1"))
        same = release_checks.source(package(build__rs="a", __cargo_vcs_info__json="2", Cargo__lock="2"))
        other = release_checks.source(package(build__rs="b", __cargo_vcs_info__json="1", Cargo__lock="1"))
        self.assertEqual(one, {"build.rs": b"a"})
        self.assertEqual(one, same)
        self.assertNotEqual(one, other)

    def test_the_first_failing_gate_ends_the_check_with_its_status(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Recorder(failing=0)
            self.assertEqual(release_checks.check(repository(directory), "0.21.0", run, gitlink=pinned), 3)
        self.assertEqual(len(run.commands), 1)

    def test_the_gitlink_reader_reports_the_commit_the_head_tree_records(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for command in (
                ["git", "init", "-q"],
                ["git", "update-index", "--add", "--cacheinfo", f"160000,{PINNED},libgit2-sys/libgit2"],
                ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x"],
            ):
                subprocess.run(command, cwd=root, check=True, capture_output=True)
            self.assertEqual(release_checks.read_gitlink(root), PINNED)

    def test_this_repositorys_manifests_are_open_and_agree(self):
        root = Path(__file__).resolve().parents[1]
        version = release_checks.api_version(root)
        self.assertEqual(release_checks.problems(root, version, gitlink=pinned), [])


if __name__ == "__main__":
    unittest.main()
