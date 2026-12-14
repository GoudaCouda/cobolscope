"""Check that parser receipts bind exact staged bytes to the pinned source."""

import json
from types import SimpleNamespace

import pytest

from scripts.parser_receipt import verify, write_receipt
from scripts.parser_source import Source

SHA = "a" * 40
NATIVE_TARGET = "x86_64-unknown-linux-gnu"


@pytest.fixture
def make_stage(tmp_path):
    (tmp_path / "Cargo.lock").write_bytes(b'[[package]]\nname = "wasm-bindgen"\nversion = "0.2.130"\n')
    pin = tmp_path / "cobol-rs.rev"
    pin.write_bytes(SHA.encode("ascii") + b"\n")
    receipt = tmp_path / "receipt.json"

    def make(target, names, features, *, dirty=False, override=False, strict=True):
        files = [tmp_path / name for name in names]
        for artifact in files:
            artifact.write_bytes(f"build output for {artifact.name}".encode("ascii"))
        source = Source(tmp_path, SHA, dirty, override)
        write_receipt(
            receipt, source, target, features, files,
            rustc_version="rustc 1.2.3", cargo_version="cargo 1.2.3",
            bindgen_version="0.2.130" if features else None,
            strict_pin=pin if strict and not (dirty or override) else None,
        )
        return SimpleNamespace(
            pin=pin,
            receipt=receipt,
            files=files,
            source=source,
            verify_as=lambda expected: verify(receipt, pin, expected, files),
        )

    return make


@pytest.fixture
def stage(make_stage):
    result = make_stage("wasm32-unknown-unknown", ["cobol_rs.js", "cobol_rs_bg.wasm"], ["wasm"])
    result.loader = result.files[0]
    return result


@pytest.fixture
def native_stage(make_stage):
    return make_stage(NATIVE_TARGET, ["cobol-rs"], [])


def test_changed_loader(stage):
    stage.loader.write_bytes(b"stale")
    with pytest.raises(ValueError, match="hash"):
        verify(stage.receipt, stage.pin, "wasm32-unknown-unknown", stage.files)


def test_cross_target(native_stage):
    with pytest.raises(ValueError, match="target"):
        native_stage.verify_as("different-target")


def test_native_receipt(native_stage):
    native_stage.verify_as(NATIVE_TARGET)


def test_wasm_receipt(stage):
    stage.verify_as("wasm32-unknown-unknown")


def test_wrong_revision(native_stage):
    native_stage.pin.write_bytes(b"b" * 40 + b"\n")
    with pytest.raises(ValueError, match="revision"):
        native_stage.verify_as(NATIVE_TARGET)


@pytest.mark.parametrize("content", [b"", b"a" * 39, b"A" * 40, b"a" * 40 + b"\n\n", b" " + b"a" * 40])
def test_malformed_pin_rejected(native_stage, content):
    native_stage.pin.write_bytes(content)
    with pytest.raises(ValueError, match="lowercase 40-hex SHA"):
        native_stage.verify_as(NATIVE_TARGET)


def test_missing_file(stage):
    stage.files[1].unlink()
    with pytest.raises(ValueError, match="Missing artifact"):
        stage.verify_as("wasm32-unknown-unknown")


def test_incomplete_file_set(stage):
    with pytest.raises(ValueError, match="file set"):
        verify(stage.receipt, stage.pin, "wasm32-unknown-unknown", [stage.loader])


def test_stale_binary(native_stage):
    native_stage.files[0].write_bytes(b"stale binary")
    with pytest.raises(ValueError, match="hash"):
        native_stage.verify_as(NATIVE_TARGET)


def test_modified_module(stage):
    stage.files[1].write_bytes(b"modified module")
    with pytest.raises(ValueError, match="hash"):
        stage.verify_as("wasm32-unknown-unknown")


@pytest.mark.parametrize(("dirty", "override"), [(True, True), (True, False), (False, True)])
def test_development_receipt_rejected(make_stage, dirty, override):
    result = make_stage(NATIVE_TARGET, ["cobol-rs"], [], dirty=dirty, override=override)
    with pytest.raises(ValueError, match="dirty|override"):
        result.verify_as(NATIVE_TARGET)


def test_duplicate_basenames_rejected(native_stage, tmp_path):
    duplicate = tmp_path / "other" / native_stage.files[0].name
    duplicate.parent.mkdir()
    duplicate.write_bytes(b"different binary")
    files = [*native_stage.files, duplicate]
    with pytest.raises(ValueError, match="Duplicate"):
        write_receipt(
            native_stage.receipt, native_stage.source, NATIVE_TARGET, [], files,
            rustc_version="rustc 1.2.3", cargo_version="cargo 1.2.3",
        )
    with pytest.raises(ValueError, match="Duplicate"):
        verify(native_stage.receipt, native_stage.pin, NATIVE_TARGET, files)


@pytest.mark.parametrize("field", ["lock_sha256", "rustc", "cargo", "profile", "features", "wasm_bindgen", "wasm_opt"])
def test_missing_metadata_rejected(native_stage, field):
    receipt = json.loads(native_stage.receipt.read_text(encoding="utf-8"))
    del receipt[field]
    native_stage.receipt.write_text(json.dumps(receipt), encoding="utf-8")
    with pytest.raises(ValueError, match=field):
        native_stage.verify_as(NATIVE_TARGET)


def test_non_strict_pinned_receipt_cannot_pass_strict_verification(make_stage):
    stage = make_stage(NATIVE_TARGET, ["cobol-rs"], [], strict=False)
    with pytest.raises(ValueError, match="strict build"):
        stage.verify_as(NATIVE_TARGET)
    verify(stage.receipt, stage.pin, NATIVE_TARGET, stage.files, allow_non_strict=True)


def test_previous_schema_requires_a_fresh_build(native_stage):
    receipt = json.loads(native_stage.receipt.read_text(encoding="utf-8"))
    receipt["schema_version"] = 1
    native_stage.receipt.write_text(json.dumps(receipt), encoding="utf-8")
    with pytest.raises(ValueError, match="schema version"):
        native_stage.verify_as(NATIVE_TARGET)
