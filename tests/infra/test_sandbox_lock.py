"""Supply-chain invariants for the self-contained sandbox Dockerfile."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

_SANDBOX = Path(__file__).resolve().parents[2] / "Dockerfile.sandbox"


def _packages():
    text = _SANDBOX.read_text(encoding="utf-8")
    _, lock = text.split("COPY <<'NPM_LOCK' package-lock.json\n")
    return json.loads(lock.split("\nNPM_LOCK\n")[0])["packages"]


def test_sandbox_locks_every_registry_tarball() -> None:
    packages = _packages()
    manifest = packages.pop("")
    for name, version in (manifest["dependencies"] | manifest["optionalDependencies"]).items():
        assert packages[f"node_modules/{name}"]["version"] == version
    for path, package in packages.items():
        name = package.get("name", path.rsplit("node_modules/", 1)[1])
        filename = f"{name.rsplit('/', 1)[-1]}-{package['version']}.tgz"
        assert package["resolved"] == f"https://registry.npmjs.org/{name}/-/{filename}"
        algorithm, digest = package["integrity"].split("-", 1)
        assert algorithm == "sha512"
        # Canonical 512-bit SRI digest. The final sextet has four zero padding bits.
        assert re.fullmatch(r"[A-Za-z0-9+/]{85}[AQgw]==", digest)


@pytest.mark.parametrize("arch", ["x64", "arm64"])
def test_linux_sandbox_has_native_packages(arch: str) -> None:
    packages = _packages()
    opencode = "x64-baseline" if arch == "x64" else arch
    for name in (
        f"@openai/codex-linux-{arch}",
        f"@anthropic-ai/claude-code-linux-{arch}",
        f"@lydell/node-pty-linux-{arch}",
        f"@xai-official/grok-linux-{arch}",
        f"opencode-linux-{opencode}",
    ):
        package = packages[f"node_modules/{name}"]
        assert package["os"] == ["linux"]
        assert package["cpu"] == [arch]


def test_sandbox_reviews_scripted_packages() -> None:
    packages = _packages()
    assert {name for name, pkg in packages.items() if pkg.get("hasInstallScript")} == {
        "node_modules/@github/keytar",
        "node_modules/node-pty",
    }
    text = _SANDBOX.read_text(encoding="utf-8")
    assert "npm ci --registry=https://registry.npmjs.org/ --ignore-scripts" in text
    assert "rm -rf @github/keytar node-pty" in text
