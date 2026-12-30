"""Use fixture media and a local signing-run fixture. No network or device access."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts.distribution.sources import repositories

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "scripts/distribution"


class DistributionTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.image = self.root / "media"
        self.image.mkdir()

    def call(self, name, platform, success=True, **settings):
        env = dict(os.environ, CROWNOS_PLATFORM=platform, **settings)
        result = subprocess.run([TOOLS / name], env=env, cwd=self.root,
                                capture_output=True, text=True, timeout=30)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)

    def test_source_sets(self):
        for platform in ("arm64", "snapdragon", "x86_64"):
            sources = repositories(platform)
            for project in ("migration-assistant", "crownui", "crownos-install-common"):
                self.assertIn(project, sources["assistant"])
            self.assertIn("crownos-iso", sources["media"])
        self.assertIn("crownos-arm", repositories("snapdragon")["media"])
        self.assertIn("crownos-snapdragon", repositories("snapdragon")["media"])
        self.assertIn("crownos-mac-intel", repositories("mac-intel")["media"])
        self.assertFalse(repositories("apple-silicon")["assistant"])
        with self.assertRaises(ValueError):
            repositories("amd64")

    def make_iso(self, files):
        for path, data in files.items():
            destination = self.root / "crownos" / path
            destination.parent.mkdir(exist_ok=True, parents=True)
            destination.write_bytes(data)
        subprocess.run(["bsdtar", "--format=iso9660", "-cf", self.image / "hardware.iso", "crownos"],
                       check=True, cwd=self.root)

    @unittest.skipUnless(shutil.which("bsdtar"), "libarchive tools required")
    def test_exact_pc_image_extraction(self):
        files = {"boot/x86_64/vmlinuz-linux": b"MZ-test",
                 "boot/x86_64/initramfs-linux.img": b"initrd",
                 "x86_64/airootfs.sfs": b"hsqs-test"}
        self.make_iso({**files, "other": b"not an installer input"})
        self.call("extract-media.sh", "x86_64")
        destination = self.image / "payload/crownos"
        self.assertEqual({str(path.relative_to(destination)): path.read_bytes()
                          for path in destination.rglob("*") if path.is_file()}, files)
        self.call("extract-media.sh", "arm64", success=False, MODELS='["Test"]')

    @unittest.skipUnless(shutil.which("bsdtar"), "libarchive tools required")
    def test_model_must_be_in_the_built_image(self):
        self.make_iso({"boot/aarch64/crownos.efi": b"MZ", "aarch64/airootfs.sfs": b"hsqs",
                       "aarch64/models": b"Board-A\nBoard-B\n", "aarch64/windows-models": b"Board-A\n"})
        self.call("extract-media.sh", "snapdragon", MODELS='["Board-A"]')
        self.call("extract-media.sh", "snapdragon", success=False, MODELS='["Board"]')
        self.call("extract-media.sh", "snapdragon", success=False, MODELS='[]')

    def mac_artifacts(self):
        gh = self.root / "gh"
        response = dict(conclusion="success", head_repository=dict(full_name="Crown-OS/crownos-mac-installer"),
                        path=".github/workflows/release-app.yml", event="push", head_branch="v0.2.0", head_sha="A"*40)
        gh.write_text("#!/bin/bash\nset -eu\ncase $1 in\n"
                      "api) echo '" + json.dumps(response) + "' ;;\n"
                      "release) cp published/* media/ ;;\n"
                      'run) [[ $* == *" --name crownos-mac-installers "* ]] ;;\n'
                      "*) exit 1 ;;\nesac\n")
        gh.chmod(0o755)
        signed = self.root / "signed"
        signed.mkdir()
        build = dict(commit=response["head_sha"], run_id="1234", catalog_public_key="a"*64,
                     install_ffi_version="0.1.0", version="0.2.0")
        (signed / "build.json").write_text(json.dumps(build))
        for platform in ("mac-intel", "apple-silicon"):
            (signed / f"CrownOS-Installer-0.2.0-{platform}.pkg").write_text(platform)
        (signed / "SHA256SUMS").write_text("".join(
            f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in signed.iterdir()))
        return dict(APP_RUN="1234", CROWNOS_CATALOG_PUBLIC_KEY="a"*64,
                    PATH=str(self.root) + os.pathsep + os.environ["PATH"])

    def test_mac_artifact_must_match_both_run_and_key(self):
        options = self.mac_artifacts()
        self.call("mac-release.sh", "mac-intel", **options)
        self.assertEqual((self.root / "native/migration-macos.pkg").read_text(), "mac-intel")
        for override in (dict(APP_RUN="2"), dict(CROWNOS_CATALOG_PUBLIC_KEY="b"*64)):
            self.call("mac-release.sh", "mac-intel", success=False, **(options | override))

    def test_apple_image_matches_the_iso_commit_minimum_app_and_models(self):
        options = self.mac_artifacts() | dict(VERSION="1.2.3", MODELS='["Mac14,2"]')
        published = self.root / "published"
        published.mkdir()
        image = published / "crownos-apple-silicon-1.2.3.json"
        image.write_text("catalog fixture")
        (self.root / "sources.json").write_text(json.dumps({"sources": {"crownos-iso": "a"*40}}))
        lock = dict(schema_version=1, version="1.2.3", packages={"iso_commit": "a"*40},
                    models={"Mac14,2": "apple,j413"}, minimum_installer="0.2.0")
        for changes in ({}, dict(packages={"iso_commit": "b"*40}), dict(minimum_installer="0.10.0"),
                        dict(models={"Mac14,20": "apple,j123"}), dict(version="1.2.2")):
            with self.subTest(changes=changes):
                metadata = published / "release-lock.json"
                metadata.write_text(json.dumps(lock | changes))
                (published / "SHA256SUMS").write_text("".join(
                    f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n"
                    for path in (image, metadata)))
                self.call("mac-release.sh", "apple-silicon", success=not changes, **options)
        self.assertEqual((self.root / "native/migration-macos.pkg").read_text(), "apple-silicon")
