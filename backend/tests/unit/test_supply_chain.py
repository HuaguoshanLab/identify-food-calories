"""Fail-closed validation for the dependency approval gate."""

from __future__ import annotations

import copy
import json
from shutil import copyfile
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from validate_supply_chain import (
    ACTIVE_PACKAGES,
    EVIDENCE_PACKAGES,
    RETIRED_PACKAGES,
    SCANNER_IDENTITY,
    ValidationError,
    build_manifest_hash,
    LockValidationError,
    check_active_packages,
    check_lock,
    main,
    validate_evidence,
)


TIMESTAMP = datetime(2026, 8, 29, 0, 0, tzinfo=UTC).isoformat().replace("+00:00", "Z")
HASH = "a" * 64
FOOD_SEARCH_APPROVED_PACKAGES = {
    ("pgvector", "pypi", "0.5.0"),
    ("langfuse", "pypi", "4.14.0"),
}


def test_evaluation_packages_are_exact_and_in_their_intended_groups() -> None:
    """Keep archived evidence intact while checking the current installation."""

    pyproject = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    runtime_dependencies = set(pyproject["project"]["dependencies"])
    dev_dependencies = set(pyproject["dependency-groups"]["dev"])

    assert not any(pin.lower().startswith("pgvector") for pin in runtime_dependencies)
    assert "pgvector" not in {item["name"] for item in tomllib.loads(Path("uv.lock").read_text())["package"]}
    assert "langfuse==4.14.0" not in runtime_dependencies
    assert dev_dependencies == {"langfuse==4.14.0"}
    assert FOOD_SEARCH_APPROVED_PACKAGES <= set(EVIDENCE_PACKAGES)
    assert RETIRED_PACKAGES == {("pgvector", "pypi", "0.5.0"), ("promptfoo", "npm", "0.122.0")}
    assert ACTIVE_PACKAGES == set(EVIDENCE_PACKAGES) - RETIRED_PACKAGES
    assert ("langfuse", "pypi", "4.14.0") in ACTIVE_PACKAGES


def test_default_cli_verifies_the_checked_in_evidence() -> None:
    assert main([]) == 0


def _manual_package(name: str, ecosystem: str, version: str) -> dict[str, str]:
    registry = "https://pypi.org/project" if ecosystem == "pypi" else "https://registry.npmjs.org"
    return {
        "name": name,
        "ecosystem": ecosystem,
        "version": version,
        "registry_url": f"{registry}/{name}/{version}",
        "owner": "verified-publisher",
        "repository_url": f"https://github.com/verified/{name}",
        "license": "MIT",
        "published_at": TIMESTAMP,
        "checked_at": TIMESTAMP,
        "reviewer": "security-reviewer",
        "registry_response_sha256": HASH,
    }


def _approved_manual_evidence() -> dict[str, Any]:
    packages = [
        _manual_package(name, ecosystem, version)
        for name, ecosystem, version in EVIDENCE_PACKAGES
    ]
    manifest: dict[str, Any] = {
        "packages": packages,
        "manifest_sha256": "",
    }
    manifest["manifest_sha256"] = build_manifest_hash(manifest)
    return {
        "schema_version": "supply-chain-evidence/v1",
        "generated_at": TIMESTAMP,
        "status": "approved",
        "manual_manifest": manifest,
    }


def test_pending_evidence_is_schema_valid_but_cannot_be_approved() -> None:
    evidence = {
        "schema_version": "supply-chain-evidence/v1",
        "generated_at": TIMESTAMP,
        "status": "pending",
        "reason": "human approval is required",
    }

    with pytest.raises(ValidationError, match="pending"):
        validate_evidence(evidence)


def test_complete_human_manifest_for_exact_package_set_passes() -> None:
    validate_evidence(_approved_manual_evidence())


@pytest.mark.parametrize(
    ("mutate", "reason"),
    [
        (
            lambda evidence: evidence["manual_manifest"]["packages"][0].pop("owner"),
            "owner",
        ),
        (
            lambda evidence: evidence["manual_manifest"]["packages"].__setitem__(
                0,
                {
                    **evidence["manual_manifest"]["packages"][0],
                    "version": "0.0.0",
                },
            ),
            "version",
        ),
        (
            lambda evidence: evidence["manual_manifest"].__setitem__(
                "manifest_sha256", "b" * 64
            ),
            "manifest_sha256",
        ),
        (
            lambda evidence: evidence["manual_manifest"]["packages"][0].__setitem__(
                "published_at", "not-a-timestamp"
            ),
            "published_at",
        ),
        (
            lambda evidence: evidence["manual_manifest"]["packages"][0].__setitem__(
                "checked_at", "2026-08-28T00:00:00Z"
            ),
            "must not precede",
        ),
        (
            lambda evidence: evidence["manual_manifest"]["packages"][0].__setitem__(
                "registry_url", "https://registry.example/langgraph/1.2.11"
            ),
            "registry_url",
        ),
        (
            lambda evidence: evidence["manual_manifest"]["packages"][0].__setitem__(
                "repository_url", "http://github.com/example/langgraph"
            ),
            "repository_url",
        ),
        (
            lambda evidence: evidence["manual_manifest"]["packages"][0].__setitem__(
                "license", ""
            ),
            "license",
        ),
    ],
)
def test_human_manifest_tampering_or_missing_fields_fails(
    mutate: object, reason: str
) -> None:
    evidence = copy.deepcopy(_approved_manual_evidence())
    mutate(evidence)  # type: ignore[operator]
    if reason != "manifest_sha256":
        evidence["manual_manifest"]["manifest_sha256"] = build_manifest_hash(
            evidence["manual_manifest"]
        )

    with pytest.raises(ValidationError, match=reason):
        validate_evidence(evidence)


def test_unknown_or_unpinned_scanner_is_rejected_even_when_present() -> None:
    package_results = [
        {
            "name": name,
            "ecosystem": ecosystem,
            "version": version,
            "status": "approved",
            "artifact_sha256": HASH,
        }
        for name, ecosystem, version in EVIDENCE_PACKAGES
    ]
    evidence = {
        "schema_version": "supply-chain-evidence/v1",
        "generated_at": TIMESTAMP,
        "status": "approved",
        "scanner": {
            **SCANNER_IDENTITY,
            "scanner_name": "slopcheck-on-path",
            "invocation": ["slopcheck", "scan"],
            "package_results": package_results,
        },
    }

    with pytest.raises(ValidationError, match="scanner_name"):
        validate_evidence(evidence)


def test_duplicate_package_records_are_rejected_after_manifest_hash_is_recomputed() -> None:
    evidence = _approved_manual_evidence()
    manifest = evidence["manual_manifest"]
    manifest["packages"][1] = copy.deepcopy(manifest["packages"][0])
    manifest["manifest_sha256"] = build_manifest_hash(manifest)

    with pytest.raises(ValidationError, match="duplicate"):
        validate_evidence(evidence)


def test_evidence_must_use_exactly_one_approval_branch() -> None:
    evidence = _approved_manual_evidence()
    evidence["scanner"] = dict(SCANNER_IDENTITY)

    with pytest.raises(ValidationError, match="exactly one"):
        validate_evidence(evidence)


def test_lock_check_accepts_exact_direct_dependencies_and_hashes() -> None:
    pins = check_lock(Path("pyproject.toml"), Path("uv.lock"))
    assert ("fastapi", "0.137.0") in pins
    assert ("langfuse", "4.14.0") in pins
    assert ("pytest", "8.4.2") in pins
    assert ("psycopg", "3.2.13") in pins


@pytest.mark.parametrize(
    ("filename", "original", "replacement", "reason"),
    [
        ("pyproject.toml", "Pillow==12.3.0", "Pillow>=12.3.0", "exact pins"),
        ("pyproject.toml", "psycopg[binary]", "psycopg", "pyproject drift"),
        ("pyproject.toml", "langfuse==4.14.0", "langfuse==4.14.1", "pyproject drift"),
        ("pyproject.toml", "pytest==8.4.2", "pytest==8.4.3", "pyproject drift"),
        ("uv.lock", 'specifier = "==0.137.0"', 'specifier = "==0.137.1"', "pyproject drift"),
        ("uv.lock", 'version = "0.137.0"', 'version = "0.137.1"', "resolved versions"),
        ("uv.lock", 'hash = "sha256:', 'hash = "md5:', "SHA-256"),
        ("uv.lock", 'hash = "sha256:', 'hash = "sha256:0', "SHA-256"),
    ],
)
def test_lock_check_rejects_direct_dependency_drift_or_missing_hash(
    tmp_path: Path, filename: str, original: str, replacement: str, reason: str
) -> None:
    for source in ("pyproject.toml", "uv.lock"):
        copyfile(source, tmp_path / source)
    path = tmp_path / filename
    contents = path.read_text(encoding="utf-8")
    assert original in contents
    path.write_text(contents.replace(original, replacement, 1), encoding="utf-8")
    with pytest.raises(LockValidationError, match=reason):
        check_lock(tmp_path / "pyproject.toml", tmp_path / "uv.lock")


def test_lock_report_excludes_the_local_project_but_requires_remote_hashes(tmp_path: Path) -> None:
    manifest = tmp_path / "pyproject.toml"
    manifest.write_text('[project]\nname = "demo"\nversion = "1.0"\ndependencies = ["remote==1.0"]\n')
    lock = tmp_path / "uv.lock"
    contents = """
[[package]]
name = "demo"
version = "1.0"
source = { editable = "." }
[package.metadata]
requires-dist = [{ name = "remote", specifier = "==1.0" }]

[[package]]
name = "remote"
version = "1.0"
source = { registry = "https://example.test/simple/" }
wheels = [{ url = "https://example.test/remote.whl", hash = "sha256:HASH" }]
"""
    lock.write_text(contents.replace("HASH", HASH))
    assert check_lock(manifest, lock) == {("remote", "1.0")}
    lock.write_text(contents.replace(', hash = "sha256:HASH"', ""))
    with pytest.raises(LockValidationError, match="SHA-256"):
        check_lock(manifest, lock)


@pytest.mark.parametrize("package", ["pgvector", "promptfoo"])
def test_archived_package_cannot_be_removed_from_the_reviewed_manifest(package):
    evidence = _approved_manual_evidence()
    manifest = evidence["manual_manifest"]
    manifest["packages"] = [item for item in manifest["packages"] if item["name"] != package]
    manifest["manifest_sha256"] = build_manifest_hash(manifest)
    with pytest.raises(ValidationError, match="package set mismatch"):
        validate_evidence(evidence)


@pytest.mark.parametrize("change", ["pin", "lock", "retired"])
def test_active_approvals_reject_npm_drift_and_retired_tools(tmp_path, change):
    manifest = json.loads(Path("../frontend/package.json").read_text())
    lock = json.loads(Path("../frontend/package-lock.json").read_text())
    if change == "pin":
        manifest["dependencies"]["eventsource-parser"] = "^3.1.0"
    elif change == "lock":
        lock["packages"]["node_modules/eventsource-parser"]["version"] = "3.1.1"
    else:
        manifest["devDependencies"]["promptfoo"] = "0.122.0"
    (tmp_path / "package.json").write_text(json.dumps(manifest))
    (tmp_path / "package-lock.json").write_text(json.dumps(lock))
    with pytest.raises(LockValidationError, match="promptfoo|eventsource-parser"):
        check_active_packages(Path("."), tmp_path)
