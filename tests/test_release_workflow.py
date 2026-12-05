"""``.github/workflows/release.yml`` read against felix-cat's release workflow (step 09, check 7).

Text checks only: the workflow itself can run only on GitHub (the dry run is the maintainer's
first ``workflow_dispatch``).
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")


def step(name: str) -> str:
    """The text of the step called ``name`` (up to the next step)."""
    match = re.search(rf"- (?:name: {re.escape(name)}|uses: {re.escape(name)})\n(.*?)(?=\n      - |\Z)", WORKFLOW, re.DOTALL)
    assert match, f"no step {name!r}"
    return match.group(0)


def test_runs_on_version_tags_and_by_hand_only():
    assert re.search(r"on:\n  push:\n    tags: \['v\*'\]\n  workflow_dispatch:", WORKFLOW)
    assert "pull_request" not in WORKFLOW


def test_permissions_are_read_only_except_for_the_release_job():
    assert re.search(r"^permissions:\n  contents: read\n", WORKFLOW, re.MULTILINE)
    job = WORKFLOW[WORKFLOW.index("    permissions:"):]
    for line in ("contents: write", "id-token: write", "attestations: write"):
        assert line in job


@pytest.mark.parametrize("action", ["actions/checkout@v7", "actions/upload-artifact@v7", "actions/attest@v4",
                                    "actions/setup-python@v7"])
def test_action_majors_match_felix_cats_workflow(action):
    assert f"uses: {action}" in WORKFLOW


def test_attestation_and_release_creation_are_tag_only():
    assert "PUBLISH: ${{ github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v') }}" in WORKFLOW
    assert "if: env.PUBLISH == 'true'" in step("Attest build provenance")
    assert "if: env.PUBLISH == 'true'" in step("Create draft release")
    assert "--draft --verify-tag" in WORKFLOW and "LASTEXITCODE" in step("Create draft release")


@pytest.mark.parametrize("name", ["Sign program files (SIGNING PLACEHOLDER)", "Sign installer (SIGNING PLACEHOLDER)"])
def test_signing_placeholders_are_gated_and_fail_on_purpose(name):
    text = step(name)
    assert "if: env.SIGNING_ENABLED == 'true'" in text
    assert "throw 'SIGNING_ENABLED is true" in text


def test_only_our_own_executables_are_named_for_signing():
    text = step("Sign program files (SIGNING PLACEHOLDER)")
    assert r"dist\MemoryServes\memoryserves.exe" in text and r"dist\MemoryServes\memoryserves-cli.exe" in text


def test_the_tag_must_equal_the_source_version():
    text = step("Version")
    assert "Bump the version first" in text
    assert r"src\memoryserves\__init__.py" in text


def test_steps_run_in_the_documented_order():
    order = ["- name: Version", "- name: Install dependencies", "- name: Lint", "- name: Test",
             "- name: Build the manual", "- name: Build the bundle", "- name: Smoke test the bundle",
             "- name: Sign program files (SIGNING PLACEHOLDER)", "- name: Install Inno Setup",
             "- name: Build installer", "- name: Sign installer (SIGNING PLACEHOLDER)", "- name: Release files",
             "- name: Attest build provenance", "- uses: actions/upload-artifact@v7", "- name: Create draft release"]
    positions = [WORKFLOW.index(name) for name in order]
    assert positions == sorted(positions)


def test_commands_match_the_local_build():
    assert "choco install innosetup -y --no-progress" in WORKFLOW
    assert "pyinstaller packaging/memoryserves.spec --noconfirm" in WORKFLOW
    assert "/DAppVersion=$env:MS_VERSION" in WORKFLOW and r"packaging\MemoryServes.iss" in WORKFLOW
    assert r"tools\make-release-files.ps1 -Version $env:MS_VERSION" in WORKFLOW
    assert "python -m sphinx -b html" in WORKFLOW
    assert "pip install --require-hashes -r requirements-dev.txt" in WORKFLOW


def test_the_artifact_holds_the_installer_and_the_checksums():
    text = step("actions/upload-artifact@v7")
    assert "name: memory-serves-${{ env.MS_VERSION }}-release" in text
    assert "packaging/Output/MemoryServes-Setup-${{ env.MS_VERSION }}.exe" in text
    assert "packaging/Output/SHA256SUMS.txt" in text
    assert "if-no-files-found: error" in text
