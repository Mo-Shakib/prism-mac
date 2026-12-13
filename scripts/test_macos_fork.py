"""Regression checks for publishing exclusively to the personal macOS channel."""

import importlib.util
import json
import pathlib
import shutil
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location("macos_fork", pathlib.Path(__file__).with_name("macos-fork.py"))
fork = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fork)


class ChannelTests(unittest.TestCase):
    def test_release_revisions_increase_without_changing_upstream_version(self):
        self.assertEqual(fork.release_version("1.3.2", 12), "1.3.2-mac.12")
        with self.assertRaises(ValueError):
            fork.release_version("1.3.2-beta.1", 12)
        with self.assertRaises(ValueError):
            fork.release_version("1.3.2", 0)

    def test_manifest_only_contains_signed_personal_arm64_updates(self):
        version = "1.3.2-mac.12"
        name = f"Prism_{version}_aarch64.app.tar.gz"
        result = fork.manifest(version, name, "test-signature\n")
        self.assertEqual(set(result["platforms"]), {"darwin-aarch64"})
        update = result["platforms"]["darwin-aarch64"]
        self.assertEqual(update["signature"], "test-signature")
        self.assertEqual(update["url"], f"https://github.com/Mo-Shakib/prism-mac/releases/download/v{version}/{name}")
        for invalid_name, signature in [(name, ""), (name.replace("aarch64", "x64"), "sig"),
                                        (name.replace("mac.12", "mac.11"), "sig")]:
            with self.subTest(invalid_name=invalid_name, signature=signature):
                with self.assertRaises(ValueError):
                    fork.manifest(version, invalid_name, signature)

    def test_missing_signature_prevents_packaging(self):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            archive = root / "bundles/macos/Prism.app.tar.gz"
            archive.parent.mkdir(parents=True)
            archive.write_bytes(b"test archive")
            with self.assertRaises(FileNotFoundError):
                fork.package(root / "bundles", root / "out", "1.3.2-mac.1", "a" * 40, "v1.3.2")
            self.assertFalse((root / "out").exists())

    def test_guard_blocks_losing_native_controls_or_restoring_official_updates(self):
        names = ["app/src-tauri/tauri.macos.conf.json", "packaging/macos/updater.pub",
                 "app/src/views/Toolbar.tsx", "app/src/components/WindowFrame.tsx",
                 "app/src/lib/win.ts", "app/src-tauri/src/main.rs", "app/src-tauri/src/windows.rs", "app/src/lib/links.ts",
                 "app/src/views/UpdateBanner.tsx", ".github/workflows/release.yml"]
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            for name in names:
                destination = root / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(fork.ROOT / name, destination)
            fork.verify(root)
            path = root / names[0]
            original = json.loads(path.read_text())
            bad_configs = []
            for field, value in [("endpoints", ["https://github.com/FortoGraphy/prism-download-manager/releases/latest/download/latest.json"]),
                                 ("pubkey", "another-key")]:
                config = json.loads(json.dumps(original))
                config["plugins"]["updater"][field] = value
                bad_configs.append(config)
            config = json.loads(json.dumps(original))
            config["app"]["windows"][0]["decorations"] = False
            bad_configs.append(config)
            for config in bad_configs:
                path.write_text(json.dumps(config))
                with self.assertRaises(ValueError):
                    fork.verify(root)
            path.write_text(json.dumps(original))
            main = root / "app/src-tauri/src/main.rs"
            source = main.read_text()
            main.write_text(source.replace(
                '#[cfg(not(target_os = "macos"))]\n    let _ = window.set_decorations',
                "let _ = window.set_decorations",
            ))
            with self.assertRaisesRegex(ValueError, "app/src-tauri/src/main.rs"):
                fork.verify(root)
            main.write_text(source)
            toolbar = root / "app/src/views/Toolbar.tsx"
            toolbar.write_text(toolbar.read_text().replace("!nativeWindowControls && <Caption />", "<Caption />"))
            with self.assertRaises(ValueError):
                fork.verify(root)


if __name__ == "__main__":
    unittest.main()
