"""Check the distribution builder with the two supported checkout layouts."""

import json
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_platforms as builder


class PlatformTest(unittest.TestCase):
    def test_profile_checkout_can_be_inside_or_beside_the_workspace(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            root = parent / "CrownOS"
            root.mkdir()
            outside = parent / "crownos-x86"
            inside = root / outside.name
            outside.mkdir()
            inside.mkdir()
            profile = 'arch = "x86_64"\nbaseline = "x86-64"\nbaseline_flags = "-march=x86-64"\n[profiles]\nx86-64 = "baseline"'
            (outside / "platform.toml").write_text(profile)
            with patch.object(builder, "ROOT", root), patch.object(builder, "PLATFORMS", ("x86",)):
                self.assertEqual(builder.profiles()["x86-64"]["repo"], outside)
                (inside / "platform.toml").write_text(profile)
                self.assertEqual(builder.profiles()["x86-64"]["repo"], inside)

    def test_all_profiles_produce_consistent_build_and_installer_settings(self):
        profiles = builder.profiles()
        self.assertEqual({p["platform"] for p in profiles.values()}, set(builder.PLATFORMS))
        for name, profile in profiles.items():
            with self.subTest(profile=name), tempfile.TemporaryDirectory() as temporary:
                output = Path(temporary)
                builder.configure(profile, output)
                details = json.loads((output / "profile.json").read_text())
                self.assertEqual(details["name"], name)
                self.assertIn(details["flags"], (output / "makepkg.conf").read_text())
                cargo = tomllib.loads((output / "cargo.toml").read_text())
                target = cargo["target"][details["arch"] + "-unknown-linux-gnu"]
                self.assertIn("-Ctarget-cpu=" + details["rust_cpu"], target["rustflags"])
                excluded = builder.package_list(profile["repo"] / "config" / "exclude-packages.list")
                packages = builder.package_list(output / "desktop.list")
                self.assertTrue(packages)
                self.assertTrue(set(packages).isdisjoint(excluded))
                self.assertEqual(len(packages), len(set(packages)))
                self.assertIn("wayland", packages)
                self.assertNotIn("refind", packages)
                if profile["platform"] == "x86":
                    self.assertTrue({"bitwarden", "mesa", "vulkan-intel", "steam-devices"} <= set(packages))
                elif profile["platform"] == "mac":
                    self.assertIn("scx-tools", packages)
                    self.assertNotIn("mesa", packages)
                elif profile["platform"] == "snapdragon":
                    self.assertTrue({"systemd-ukify", "vulkan-freedreno"}.isdisjoint(packages))
                if details["arch"] == "aarch64":
                    self.assertTrue(details["device_tree"])
                    self.assertNotIn("vulkan-intel", packages)
