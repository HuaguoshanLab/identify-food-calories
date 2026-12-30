"""Validate pinned supply-chain evidence without executing a scanner from PATH.

Validate the original evidence as a whole, then check its active pins against
the repository manifests. No scanner, package manager or network is invoked.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tomllib
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


SCHEMA_VERSION = "supply-chain-evidence/v1"
EVIDENCE_PACKAGES: tuple[tuple[str, str, str], ...] = (
    ("fastapi", "pypi", "0.137.0"),
    ("langgraph", "pypi", "1.2.11"),
    ("langgraph-checkpoint-postgres", "pypi", "3.1.2"),
    ("pgvector", "pypi", "0.5.0"),
    ("langfuse", "pypi", "4.14.0"),
    ("eventsource-parser", "npm", "3.1.0"),
    ("arize-phoenix", "pypi", "18.1.0"),
    ("arize-phoenix-otel", "pypi", "0.17.1"),
    ("openinference-instrumentation-langchain", "pypi", "0.1.72"),
    ("pillow", "pypi", "12.3.0"),
    ("python-multipart", "pypi", "0.0.32"),
    ("promptfoo", "npm", "0.122.0"),
)
SCANNER_IDENTITY: dict[str, str] = {
    "scanner_name": "slopcheck",
    "scanner_version": "0.6.1",
    "source_repository": "https://github.com/0xToxSec/slopcheck",
    "release_artifact_sha256": "5d00bd5a235b46d5775f3a7d868bbca2eacf6b33211894ffaaaa6d8f3ea3dac8",
}

SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
# Removing records from the original reviewed manifest would invalidate its hash.
RETIRED_PACKAGES = {("pgvector", "pypi", "0.5.0"), ("promptfoo", "npm", "0.122.0")}
ACTIVE_PACKAGES = set(EVIDENCE_PACKAGES) - RETIRED_PACKAGES
PACKAGE_FIELDS = {
    "name",
    "ecosystem",
    "version",
    "registry_url",
    "owner",
    "repository_url",
    "license",
    "published_at",
    "checked_at",
    "reviewer",
    "registry_response_sha256",
}


class ValidationError(ValueError):
    """The evidence cannot authorize an install."""


class LockValidationError(ValidationError):
    """A lock no longer represents the project's exact direct dependency pins."""


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise LockValidationError(f"cannot read {path}: {error}") from error


def _direct_pins(values: object, marker: str | None = None) -> list[dict[str, object]]:
    if not isinstance(values, list):
        raise LockValidationError("dependency groups must be lists")
    pins = []
    for dependency in values:
        match = re.fullmatch(r"([\w.-]+)(?:\[([\w.,-]+)\])?==([\w.+!-]+)", str(dependency))
        if not match:
            raise LockValidationError("direct dependencies must be exact pins")
        name, extras, version = match.groups()
        pin: dict[str, object] = {"name": re.sub(r"[-_.]+", "-", name.lower()), "specifier": "==" + version}
        if extras:
            pin["extras"] = sorted(extras.split(","))
        if marker:
            pin["marker"] = marker
        pins.append(pin)
    return sorted(pins, key=lambda entry: str(entry["name"]))


def _locked_packages(packages: list[dict[str, Any]]) -> set[tuple[str, str]]:
    """Check every remote artifact, including transitive and platform-specific wheels."""
    versions = set()
    for package in packages:
        name = _as_string(package.get("name"), "package.name")
        version = _as_string(package.get("version"), "package.version")
        source = _as_object(package.get("source"), "package.source")
        _validate_https_url(source.get("registry"), f"{name}.registry")
        wheels = package.get("wheels", [])
        if not isinstance(wheels, list):
            raise LockValidationError(f"{name} wheels must be a list")
        artifacts = ([package["sdist"]] if "sdist" in package else []) + wheels
        if not artifacts:
            raise LockValidationError(f"{name} has no SHA-256 locked artifacts")
        for artifact in artifacts:
            item = _as_object(artifact, f"{name}.artifact")
            _validate_https_url(item.get("url"), f"{name}.url")
            if not re.fullmatch(r"sha256:[a-f0-9]{64}", str(item.get("hash"))):
                raise LockValidationError(f"{name} is missing a valid SHA-256 lock hash")
        versions.add((name, version))
    return versions


def check_lock(pyproject: Path, lock: Path) -> set[tuple[str, str]]:
    """Match direct pins, extras and dependency groups to uv's editable project metadata."""
    manifest = _read_toml(pyproject)
    project = _as_object(manifest.get("project"), "pyproject.project")
    required = _direct_pins(project.get("dependencies", []))
    optional = _as_object(project.get("optional-dependencies", {}), "optional-dependencies")
    for group, entries in optional.items():
        required.extend(_direct_pins(entries, f"extra == '{group}'"))
    groups = _as_object(manifest.get("dependency-groups", {}), "dependency-groups")
    development = {group: _direct_pins(entries) for group, entries in groups.items()}

    packages = _read_toml(lock).get("package")
    if not isinstance(packages, list) or not all(isinstance(item, dict) for item in packages):
        raise LockValidationError("uv.lock must contain a package list")
    roots = [item for item in packages if item.get("source") == {"editable": "."}]
    if len(roots) != 1 or roots[0].get("name") != project.get("name") or roots[0].get("version") != project.get("version"):
        raise LockValidationError("pyproject drift in editable project")
    root = roots[0]
    metadata = _as_object(root.get("metadata"), "uv.lock project metadata")
    required.sort(key=lambda entry: str(entry["name"]))
    if metadata.get("requires-dist", []) != required or metadata.get("requires-dev", {}) != development:
        raise LockValidationError("pyproject drift in direct dependency lock")
    resolved = _locked_packages([item for item in packages if item is not root])
    direct = required + [pin for group in development.values() for pin in group]
    pins = {(str(pin["name"]), str(pin["specifier"])[2:]) for pin in direct}
    if not pins <= resolved:
        raise LockValidationError("pyproject drift in resolved versions")
    return pins


def check_active_packages(backend: Path, frontend: Path) -> None:
    """Bind the reviewed subset to current pins without extending approval to other packages."""
    python_pins = check_lock(backend / "pyproject.toml", backend / "uv.lock")
    manifest = _as_object(_load_json(frontend / "package.json"), "package.json")
    packages = _as_object(_load_json(frontend / "package-lock.json"), "package-lock.json")
    npm = _as_object(packages.get("packages"), "packages")
    root = _as_object(npm.get(""), "npm root")
    for name, ecosystem, version in ACTIVE_PACKAGES:
        if ecosystem == "pypi":
            if (name, version) not in python_pins:
                raise LockValidationError(f"{name} does not match the reviewed Python pin")
        else:
            installed = _as_object(npm.get(f"node_modules/{name}"), name)
            if installed.get("version") != version or any(
                _as_object(doc.get("dependencies"), "dependencies").get(name) != version
                for doc in (manifest, root)
            ):
                raise LockValidationError(f"{name} does not match the reviewed npm pin")
    for name, ecosystem, _version in RETIRED_PACKAGES:
        if ecosystem == "pypi":
            present = any(package == name for package, _ in python_pins)
        else:
            present = f"node_modules/{name}" in npm or any(
                name in _as_object(doc.get(section, {}), section)
                for doc in (manifest, root) for section in ("dependencies", "devDependencies")
            )
        if present:
            raise LockValidationError(f"{name} is archived and has no current approval")


def _as_object(value: object, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValidationError(f"{path} must be an object")
    return value


def _as_string(value: object, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{path} must be a non-empty string")
    return value


def _validate_timestamp(value: object, path: str) -> datetime:
    text = _as_string(value, path)
    if not text.endswith("Z"):
        raise ValidationError(f"{path} must be an ISO-8601 UTC timestamp ending in Z")
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValidationError(f"{path} must be an ISO-8601 timestamp") from error


def _validate_sha256(value: object, path: str) -> None:
    if not isinstance(value, str) or not SHA256_RE.fullmatch(value):
        raise ValidationError(f"{path} must be a lowercase SHA-256 hex digest")


def _validate_https_url(value: object, path: str) -> str:
    url = _as_string(value, path)
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValidationError(f"{path} must be an HTTPS URL")
    return url


def build_manifest_hash(manifest: dict[str, object]) -> str:
    """Hash a manifest's signed content, excluding its self-referential hash."""

    signed = {key: value for key, value in manifest.items() if key != "manifest_sha256"}
    payload = json.dumps(
        signed, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _validate_package(
    record: object, index: int, evidence_generated_at: datetime
) -> tuple[str, str, str]:
    package = _as_object(record, f"packages[{index}]")
    actual_fields = set(package)
    if actual_fields != PACKAGE_FIELDS:
        missing = sorted(PACKAGE_FIELDS - actual_fields)
        extras = sorted(actual_fields - PACKAGE_FIELDS)
        raise ValidationError(
            f"packages[{index}] fields mismatch; missing={missing}, extra={extras}"
        )

    name = _as_string(package["name"], f"packages[{index}].name")
    ecosystem = _as_string(package["ecosystem"], f"packages[{index}].ecosystem")
    version = _as_string(package["version"], f"packages[{index}].version")
    if ecosystem not in {"pypi", "npm"}:
        raise ValidationError(f"packages[{index}].ecosystem must be pypi or npm")
    expected_registry_host = "pypi.org" if ecosystem == "pypi" else "registry.npmjs.org"
    registry_url = _validate_https_url(
        package["registry_url"], f"packages[{index}].registry_url"
    )
    if urlparse(registry_url).netloc != expected_registry_host:
        raise ValidationError(
            f"packages[{index}].registry_url must use {expected_registry_host}"
        )
    if name not in registry_url or version not in registry_url:
        raise ValidationError(
            f"packages[{index}].registry_url must identify the exact name and version"
        )
    _as_string(package["owner"], f"packages[{index}].owner")
    _validate_https_url(package["repository_url"], f"packages[{index}].repository_url")
    _as_string(package["license"], f"packages[{index}].license")
    published_at = _validate_timestamp(package["published_at"], f"packages[{index}].published_at")
    checked_at = _validate_timestamp(package["checked_at"], f"packages[{index}].checked_at")
    if checked_at < published_at:
        raise ValidationError(f"packages[{index}].checked_at must not precede published_at")
    if checked_at > evidence_generated_at:
        raise ValidationError(
            f"packages[{index}].checked_at must not follow evidence.generated_at"
        )
    _as_string(package["reviewer"], f"packages[{index}].reviewer")
    _validate_sha256(
        package["registry_response_sha256"],
        f"packages[{index}].registry_response_sha256",
    )
    return name, ecosystem, version


def _validate_exact_package_set(
    records: object, path: str, evidence_generated_at: datetime
) -> None:
    if not isinstance(records, list):
        raise ValidationError(f"{path} must be a list")
    actual = {
        _validate_package(record, index, evidence_generated_at)
        for index, record in enumerate(records)
    }
    if len(actual) != len(records):
        raise ValidationError(f"{path} contains duplicate package records")
    if actual != set(EVIDENCE_PACKAGES):
        raise ValidationError(
            f"{path} package set mismatch; expected={sorted(EVIDENCE_PACKAGES)}, actual={sorted(actual)}"
        )


def _validate_manual_manifest(value: object, evidence_generated_at: datetime) -> None:
    manifest = _as_object(value, "manual_manifest")
    if set(manifest) != {"packages", "manifest_sha256"}:
        raise ValidationError("manual_manifest must contain only packages and manifest_sha256")
    _validate_sha256(manifest["manifest_sha256"], "manual_manifest.manifest_sha256")
    expected_hash = build_manifest_hash(manifest)
    if manifest["manifest_sha256"] != expected_hash:
        raise ValidationError("manual_manifest.manifest_sha256 does not match canonical content")
    _validate_exact_package_set(
        manifest["packages"], "manual_manifest.packages", evidence_generated_at
    )


def _validate_scanner(value: object, evidence_generated_at: datetime) -> None:
    scanner = _as_object(value, "scanner")
    required = {*SCANNER_IDENTITY, "invocation", "package_results"}
    if set(scanner) != required:
        raise ValidationError(f"scanner fields must be exactly {sorted(required)}")
    for field, expected in SCANNER_IDENTITY.items():
        if scanner[field] != expected:
            raise ValidationError(f"scanner.{field} must match the pinned scanner identity")
    invocation = scanner["invocation"]
    if not isinstance(invocation, list) or len(invocation) < 2:
        raise ValidationError("scanner.invocation must record a non-empty structured command")
    if any(not isinstance(argument, str) or not argument for argument in invocation):
        raise ValidationError("scanner.invocation arguments must be non-empty strings")
    _validate_exact_package_set(
        scanner["package_results"], "scanner.package_results", evidence_generated_at
    )


def validate_evidence(evidence: object) -> None:
    """Validate all original records, including retired dependencies."""

    document = _as_object(evidence, "evidence")
    for field in ("schema_version", "generated_at", "status"):
        if field not in document:
            raise ValidationError(f"evidence.{field} is required")
    if document["schema_version"] != SCHEMA_VERSION:
        raise ValidationError(f"evidence.schema_version must be {SCHEMA_VERSION}")
    generated_at = _validate_timestamp(document["generated_at"], "evidence.generated_at")
    status = document["status"]
    if status == "pending":
        _as_string(document.get("reason"), "evidence.reason")
        if "scanner" in document or "manual_manifest" in document:
            raise ValidationError("pending evidence must not carry an approval branch")
        raise ValidationError("evidence is pending human review and cannot authorize install")
    if status != "approved":
        raise ValidationError("evidence.status must be pending or approved")
    approval_branches = [key for key in ("scanner", "manual_manifest") if key in document]
    if len(approval_branches) != 1:
        raise ValidationError("approved evidence must use exactly one approval branch")
    unexpected = set(document) - {"schema_version", "generated_at", "status", *approval_branches}
    if unexpected:
        raise ValidationError(f"evidence has unexpected fields: {sorted(unexpected)}")
    if approval_branches[0] == "scanner":
        _validate_scanner(document["scanner"], generated_at)
    else:
        _validate_manual_manifest(document["manual_manifest"], generated_at)


def _load_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ValidationError(f"cannot read {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise ValidationError(f"invalid JSON in {path}: {error}") from error


def _self_test() -> None:
    package_records = [
        {
            "name": name,
            "ecosystem": ecosystem,
            "version": version,
            "registry_url": (
                f"https://pypi.org/project/{name}/{version}"
                if ecosystem == "pypi"
                else f"https://registry.npmjs.org/{name}/{version}"
            ),
            "owner": "security-reviewer",
            "repository_url": f"https://github.com/example/{name}",
            "license": "MIT",
            "published_at": "2026-08-29T00:00:00Z",
            "checked_at": "2026-08-29T00:00:00Z",
            "reviewer": "security-reviewer",
            "registry_response_sha256": "a" * 64,
        }
        for name, ecosystem, version in EVIDENCE_PACKAGES
    ]
    manifest: dict[str, object] = {"packages": package_records, "manifest_sha256": ""}
    manifest["manifest_sha256"] = build_manifest_hash(manifest)
    validate_evidence(
        {
            "schema_version": SCHEMA_VERSION,
            "generated_at": "2026-08-29T00:00:00Z",
            "status": "approved",
            "manual_manifest": manifest,
        }
    )
    try:
        validate_evidence(
            {
                "schema_version": SCHEMA_VERSION,
                "generated_at": "2026-08-29T00:00:00Z",
                "status": "pending",
                "reason": "human review required",
            }
        )
    except ValidationError:
        return
    raise AssertionError("pending evidence must fail closed")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command")
    verify = subparsers.add_parser("verify", help="validate a pinned evidence file")
    verify.add_argument(
        "--schema", type=Path, default=Path("supply-chain-evidence-v1.schema.json")
    )
    verify.add_argument(
        "--evidence", type=Path, default=Path("supply-chain-evidence.json")
    )
    subparsers.add_parser("self-test", help="run deterministic validator smoke checks")
    parser.set_defaults(
        command="verify",
        schema=Path("supply-chain-evidence-v1.schema.json"),
        evidence=Path("supply-chain-evidence.json"),
    )
    args = parser.parse_args(argv)
    try:
        if args.command == "self-test":
            _self_test()
        else:
            schema = _as_object(_load_json(args.schema), "schema")
            if schema.get("$id") != "https://food-agent.local/schemas/supply-chain-evidence/v1":
                raise ValidationError("schema is not the pinned supply-chain evidence v1 contract")
            validate_evidence(_load_json(args.evidence))
            backend = Path(__file__).resolve().parent
            check_active_packages(backend, backend.parent / "frontend")
    except (AssertionError, ValidationError) as error:
        print(f"SUPPLY-CHAIN GATE: FAIL: {error}", file=sys.stderr)
        return 1
    print("SUPPLY-CHAIN GATE: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
