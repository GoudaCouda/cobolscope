"""Tests for pinning parser source with temporary Git repositories."""

from __future__ import annotations

import subprocess
import stat
from pathlib import Path

import pytest

from scripts import parser_build, parser_source
from scripts.parser_source import remove_checkout, resolve


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), *args], text=True
    ).strip()


@pytest.fixture
def local_origin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str]:
    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init")
    git(origin, "config", "user.name", "Parser Test")
    git(origin, "config", "user.email", "parser-test@example.invalid")
    git(origin, "config", "core.autocrlf", "false")
    (origin / "Cargo.lock").write_bytes(b"version = 3\n")
    config = origin / ".cargo" / "config.toml"
    config.parent.mkdir()
    config.write_bytes(
        b'[target.wasm32-unknown-unknown]\nrustflags = ["-C", "link-arg=-zstack-size=8388608"]\n'
    )
    git(origin, "add", "Cargo.lock", ".cargo/config.toml")
    git(origin, "commit", "-m", "Pinned commit")
    sha = git(origin, "rev-parse", "HEAD")
    git(origin, "rm", "Cargo.lock")
    git(origin, "commit", "-m", "Newer commit without a lock file")
    pin = tmp_path / "cobol-rs.rev"
    pin.write_text(sha + "\n", encoding="ascii")
    monkeypatch.setattr(parser_source, "REPO_URL", str(origin))
    return pin, sha


def test_default_ignores_sibling(tmp_path, local_origin):
    pin, sha = local_origin
    (tmp_path / "cobol-rs").mkdir()
    result = resolve(pin, tmp_path / "build", None, True)
    assert (result.sha, result.override, result.dirty) == (sha, False, False)


def test_strict_build_directory_accepts_pinned_wasm_stack_config(tmp_path, local_origin):
    pin, sha = local_origin
    with parser_build.build_directory(pin, tmp_path / "build", None, True) as (source, _):
        assert source.sha == sha
        assert b"link-arg=-zstack-size=8388608" in (source.path / ".cargo" / "config.toml").read_bytes()


def test_strict_build_directory_rejects_ignored_checkout_config(tmp_path, local_origin, monkeypatch):
    pin, _ = local_origin

    def resolve_with_ignored_config(*args):
        source = resolve(*args)
        info = source.path / ".git" / "info"
        info.mkdir(exist_ok=True)
        (info / "exclude").write_bytes(b".cargo/config\n")
        (source.path / ".cargo" / "config").write_bytes(b'[profile.release]\nopt-level = 0\n')
        assert git(source.path, "status", "--porcelain") == ""
        return source

    monkeypatch.setattr(parser_build, "resolve", resolve_with_ignored_config)
    with pytest.raises(ValueError, match="Cargo configuration"):
        with parser_build.build_directory(pin, tmp_path / "build", None, True):
            pytest.fail("Cargo would prefer the untracked legacy config file")


def test_reject_override(tmp_path, local_origin):
    with pytest.raises(ValueError, match="override"):
        resolve(local_origin[0], tmp_path, tmp_path, True)


def test_pinned_lock_bytes_survive_global_autocrlf(tmp_path, local_origin, monkeypatch):
    global_config = tmp_path / "gitconfig"
    global_config.write_text("[core]\n    autocrlf = true\n", encoding="ascii")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(global_config))

    result = resolve(local_origin[0], tmp_path / "build", None, True)

    assert (result.path / "Cargo.lock").read_bytes() == b"version = 3\n"


def test_cleanup_handles_read_only_objects(tmp_path, local_origin):
    work = tmp_path / "build"
    result = resolve(local_origin[0], work, None, True)
    readonly = result.path / ".git" / "objects" / "read-only"
    readonly.write_bytes(b"git object")
    readonly.chmod(stat.S_IREAD)
    unrelated = work / "keep"
    unrelated.write_bytes(b"unrelated")

    remove_checkout(result.path)

    assert not result.path.exists()
    assert unrelated.read_bytes() == b"unrelated"


@pytest.mark.parametrize(
    "content",
    (b"", b"a" * 39, b"A" * 40, b"a" * 40 + b"\n\n", b" " + b"a" * 40),
)
def test_reject_malformed_pin(tmp_path, local_origin, content):
    pin, _ = local_origin
    pin.write_bytes(content)
    with pytest.raises(ValueError, match="lowercase 40-hex SHA"):
        resolve(pin, tmp_path / "build", None, True)


def test_reject_pinned_tree_without_cargo_lock(tmp_path, local_origin):
    pin, _ = local_origin
    latest = git(tmp_path / "origin", "rev-parse", "HEAD")
    pin.write_text(latest + "\n", encoding="ascii")
    with pytest.raises(RuntimeError, match="missing Cargo.lock"):
        resolve(pin, tmp_path / "build", None, True)


def test_failed_fetch_does_not_use_branch_tip(tmp_path, local_origin):
    pin, _ = local_origin
    pin.write_text("a" * 40 + "\n", encoding="ascii")
    with pytest.raises(RuntimeError, match="git fetch failed"):
        resolve(pin, tmp_path / "build", None, True)


def test_explicit_dirty_checkout_records_actual_head(tmp_path, local_origin):
    pin, pinned = local_origin
    origin = tmp_path / "origin"
    latest = git(origin, "rev-parse", "HEAD")
    (origin / "Cargo.lock").write_text("version = 3\n", encoding="utf-8")
    result = resolve(pin, tmp_path / "build", origin, False)
    assert latest != pinned
    assert (result.path, result.sha, result.dirty, result.override) == (
        origin, latest, True, True
    )


def test_preserves_existing_checkout(tmp_path, local_origin):
    pin, pinned = local_origin
    work = tmp_path / "build"
    work.mkdir()
    old_checkout = work / "cobol-rs"
    git(work, "clone", str(tmp_path / "origin"), str(old_checkout))
    latest = git(old_checkout, "rev-parse", "HEAD")
    (old_checkout / "local-edit.txt").write_text("Keep me", encoding="utf-8")

    first = resolve(pin, work, None, True)
    second = resolve(pin, work, None, True)
    assert first.path.parent == second.path.parent == work
    assert first.path != second.path
    assert first.sha == second.sha == pinned
    assert git(old_checkout, "rev-parse", "HEAD") == latest != pinned
    assert (old_checkout / "local-edit.txt").read_text(encoding="utf-8") == "Keep me"


def test_ignores_inherited_git_repository_targets(tmp_path, local_origin, monkeypatch):
    pin, pinned = local_origin
    origin = tmp_path / "origin"
    existing = tmp_path / "existing"
    git(tmp_path, "clone", str(origin), str(existing))
    latest = git(existing, "rev-parse", "HEAD")
    branch = git(existing, "symbolic-ref", "HEAD")
    index = existing / ".git" / "index"
    old_index = index.read_bytes()
    with monkeypatch.context() as env:
        env.setenv("GIT_DIR", str(existing / ".git"))
        env.setenv("GIT_WORK_TREE", str(existing))
        env.setenv("GIT_INDEX_FILE", str(index))
        result = resolve(pin, tmp_path / "build", None, True)

    assert result.sha == git(result.path, "rev-parse", "HEAD") == pinned
    assert git(existing, "rev-parse", "HEAD") == latest
    assert git(existing, "symbolic-ref", "HEAD") == branch
    assert index.read_bytes() == old_index
    assert not (existing / "Cargo.lock").exists()
    assert not (existing / ".git" / "FETCH_HEAD").exists()


def test_offline_mirror_materializes_only_the_pin(tmp_path, local_origin, monkeypatch):
    pin, pinned = local_origin
    work = tmp_path / "build"
    work.mkdir()
    git(work, "clone", "--bare", str(tmp_path / "origin"), "offline.git")
    monkeypatch.setattr(parser_source, "REPO_URL", str(tmp_path / "unavailable"))

    result = resolve(pin, work, None, True)

    assert (result.sha, result.override, result.dirty) == (pinned, False, False)
    assert (result.path / "Cargo.lock").read_text(encoding="utf-8") == "version = 3\n"
    assert git(result.path, "for-each-ref") == ""
    assert git(result.path, "rev-list", "--count", "HEAD") == "1"


def test_offline_mirror_without_pin_fails_closed(tmp_path, local_origin):
    pin, _ = local_origin
    work = tmp_path / "build"
    work.mkdir()
    git(work, "init", "--bare", "offline.git")
    with pytest.raises(RuntimeError, match="git fetch failed"):
        resolve(pin, work, None, True)
