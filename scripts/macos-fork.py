"""Validate and package the personal macOS update channel. No private keys live here."""

import argparse
import datetime
import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPOSITORY = "Mo-Shakib/prism-mac"
ENDPOINT = f"https://github.com/{REPOSITORY}/releases/latest/download/latest.json"


def verify(root=ROOT):
    config = json.loads((root / "app/src-tauri/tauri.macos.conf.json").read_text())
    main = next(w for w in config["app"]["windows"] if w["label"] == "main")
    if main.get("decorations") is not True or main.get("titleBarStyle") != "Visible":
        raise ValueError("Native macOS title-bar controls must remain enabled")
    if set(config["bundle"]["targets"]) != {"app", "dmg"}:
        raise ValueError("This fork must only package macOS app/dmg bundles")
    updater = config["plugins"]["updater"]
    if updater["endpoints"] != [ENDPOINT]:
        raise ValueError("Refusing a build that could update from outside the personal fork")
    public_key = (root / "packaging/macos/updater.pub").read_text().strip()
    if not public_key or updater["pubkey"] != public_key:
        raise ValueError("The app must trust the personal updater signing key")
    required = {
        "app/src/views/Toolbar.tsx": ["!nativeWindowControls && <Caption />"],
        "app/src/components/WindowFrame.tsx": ["!nativeWindowControls", "win.onCloseRequested(close)"],
        "app/src/lib/win.ts": ["nativeWindowControls = inTauri && IS_MAC"],
        "app/src-tauri/src/main.rs": [
            '#[cfg(not(target_os = "macos"))]\n    let _ = window.set_decorations(settings.appearance.system_title_bar);',
        ],
        "app/src-tauri/src/windows.rs": [
            'let native_macos_frame = cfg!(target_os = "macos") && kind != "dropzone";',
            ".decorations(\n            native_macos_frame",
        ],
        "app/src/lib/links.ts": [f'https://github.com/{REPOSITORY}'],
        "app/src/views/UpdateBanner.tsx": ['`${UPDATE_REPO_URL}/releases`'],
    }
    for name, markers in required.items():
        source = (root / name).read_text()
        for marker in markers:
            if marker not in source:
                raise ValueError(f"macOS customization needs review after upstream changes: {name}")
    legacy = (root / ".github/workflows/release.yml").read_text()
    if legacy.count("github.repository == 'FortoGraphy/prism-download-manager'") < 2:
        raise ValueError("The upstream release workflow must not publish from this fork")


def release_version(base, number):
    if not re.fullmatch(r"\d+\.\d+\.\d+", base):
        raise ValueError("Only stable upstream versions are released automatically")
    if number < 1:
        raise ValueError("A positive GitHub Actions run number is required")
    return f"{base}-mac.{number}"


def manifest(version, bundle, signature):
    if not re.fullmatch(r"\d+\.\d+\.\d+-mac\.\d+", version):
        raise ValueError("Expected a personal macOS release version")
    expected = f"Prism_{version}_aarch64.app.tar.gz"
    if bundle != expected or not signature.strip():
        raise ValueError("Only a signed ARM64 bundle for this exact version can be published")
    return {
        "version": version,
        "notes": "Personal Apple Silicon build with native macOS window controls.",
        "pub_date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platforms": {
            "darwin-aarch64": {
                "signature": signature.strip(),
                "url": f"https://github.com/{REPOSITORY}/releases/download/v{version}/{bundle}",
            }
        },
    }


def package(bundle_dir, destination, version, source, upstream):
    if not re.fullmatch(r"[0-9a-f]{40}", source):
        raise ValueError("A full source commit is required")
    if not re.fullmatch(r"v\d+\.\d+\.\d+", upstream):
        raise ValueError("A stable upstream release tag is required")
    archive = bundle_dir / "macos/Prism.app.tar.gz"
    signature = archive.with_name(archive.name + ".sig")
    dmg = bundle_dir / f"dmg/Prism_{version}_aarch64.dmg"
    name = f"Prism_{version}_aarch64.app.tar.gz"
    data = manifest(version, name, signature.read_text())
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copy2(archive, destination / name)
    shutil.copy2(signature, destination / (name + ".sig"))
    shutil.copy2(dmg, destination / dmg.name)
    (destination / "latest.json").write_text(json.dumps(data, indent=2) + "\n")
    (destination / "RELEASE_NOTES.md").write_text(
        f"Prism {version} for Apple Silicon, built from `{source}`.\n\n"
        f"Includes upstream [{upstream}](https://github.com/FortoGraphy/prism-download-manager/releases/tag/{upstream}) "
        "with native macOS close, minimize and full-screen controls.\n\n"
        "Updates are signed by Mo-Shakib/prism-mac and stay on this fork's channel. "
        "The app is ad-hoc signed and is not Apple-notarized.\n\n"
        "For the first installation, open the DMG and drag Prism to Applications. "
        "Replace any older local/official build once; subsequent in-app updates use this fork.\n"
    )
    checksums = []
    for file in sorted(destination.iterdir()):
        if file.is_file() and file.name != "SHA256SUMS.txt":
            checksums.append(f"{hashlib.sha256(file.read_bytes()).hexdigest()}  {file.name}\n")
    (destination / "SHA256SUMS.txt").write_text("".join(checksums))


def create_dmg(bundle_dir, version, root=ROOT):
    # Avoid Finder AppleScript: it is unreliable on unattended GitHub runners.
    if not re.fullmatch(r"\d+\.\d+\.\d+-mac\.\d+", version):
        raise ValueError("Expected a personal macOS release version")
    destination = bundle_dir / f"dmg/Prism_{version}_aarch64.dmg"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="prism-macos-dmg-") as directory:
        stage = pathlib.Path(directory) / "Prism"
        stage.mkdir()
        shutil.copytree(bundle_dir / "macos/Prism.app", stage / "Prism.app", symlinks=True)
        (stage / "Applications").symlink_to("/Applications", target_is_directory=True)
        extensions = stage / "Browser Extension"
        extensions.mkdir()
        for browser, name in [("chromium", "Chrome, Edge, Brave"), ("firefox", "Firefox")]:
            shutil.copytree(root / f"extension/build/{browser}", extensions / name)
        shutil.copy2(root / "packaging/macos/README-extension.txt", extensions / "How to install.txt")
        subprocess.run(["hdiutil", "create", "-volname", "Prism", "-srcfolder", str(stage),
                        "-ov", "-format", "UDZO", str(destination.resolve())], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("verify")
    version_parser = sub.add_parser("version")
    version_parser.add_argument("number", type=int)
    version_parser.add_argument("config", type=pathlib.Path)
    dmg_parser = sub.add_parser("dmg")
    dmg_parser.add_argument("version")
    dmg_parser.add_argument("--bundles", type=pathlib.Path,
                            default=ROOT / "target/aarch64-apple-darwin/release/bundle")
    package_parser = sub.add_parser("package")
    package_parser.add_argument("version")
    package_parser.add_argument("source")
    package_parser.add_argument("upstream")
    package_parser.add_argument("--bundles", type=pathlib.Path,
                                default=ROOT / "target/aarch64-apple-darwin/release/bundle")
    package_parser.add_argument("--out", type=pathlib.Path, default=ROOT / "dist-release")
    args = parser.parse_args()
    if args.command == "verify":
        verify()
        print("Native macOS controls and the personal update channel are intact.")
    elif args.command == "version":
        base = json.loads((ROOT / "app/src-tauri/tauri.conf.json").read_text())["version"]
        version = release_version(base, args.number)
        args.config.write_text(json.dumps({
            "version": version,
            "bundle": {"createUpdaterArtifacts": True, "macOS": {"bundleVersion": str(args.number)}},
        }) + "\n")
        print(version)
    elif args.command == "dmg":
        create_dmg(args.bundles, args.version)
    else:
        package(args.bundles, args.out, args.version, args.source, args.upstream)


if __name__ == "__main__":
    main()
