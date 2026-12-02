"""Install the official Antigravity binary locally, verifying its release checksum."""
import hashlib
import json
import os
import platform
import tarfile
import tempfile
import urllib.request
from pathlib import Path

BASE = "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app"


def main():
    system = {"Darwin": "darwin", "Linux": "linux"}.get(platform.system())
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "amd64", "AMD64": "amd64"}.get(platform.machine())
    if not system or not arch:
        raise SystemExit("Install Antigravity CLI from https://antigravity.google/cli for this platform.")
    destination = Path(__file__).resolve().parents[1] / "antigravity-runtime"
    destination.mkdir(exist_ok=True)
    with urllib.request.urlopen(f"{BASE}/manifests/{system}_{arch}.json", timeout=30) as response:
        manifest = json.load(response)
    if not str(manifest.get("url", "")).startswith("https://") or len(manifest.get("sha512", "")) != 128:
        raise SystemExit("Invalid official release manifest.")
    with tempfile.TemporaryDirectory(prefix=".install-", dir=destination) as directory:
        payload = Path(directory) / "payload"
        checksum, size = hashlib.sha512(), 0
        with urllib.request.urlopen(manifest["url"], timeout=60) as response, payload.open("wb") as output:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > 300 * 1024 * 1024:
                    raise SystemExit("Runtime download exceeds 300 MiB.")
                checksum.update(chunk)
                output.write(chunk)
        if checksum.hexdigest() != manifest["sha512"]:
            raise SystemExit("Antigravity checksum verification failed; nothing was installed.")
        binary = Path(directory) / "agy"
        if ".tar.gz" in manifest["url"]:
            with tarfile.open(payload, "r:gz") as archive:
                member = archive.getmember("antigravity")
                if not member.isfile() or member.size > 300 * 1024 * 1024:
                    raise SystemExit("Invalid runtime archive member.")
                with archive.extractfile(member) as source, binary.open("wb") as output:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        output.write(chunk)
        else:
            payload.rename(binary)
        binary.chmod(0o755)
        os.replace(binary, destination / "agy")
    (destination / "release.json").write_text(json.dumps({"version": manifest.get("version"), "sha512": manifest["sha512"]}, indent=2) + "\n")
    print(json.dumps({"installed": str(destination / "agy"), "version": manifest.get("version"), "checksum_verified": True}))


if __name__ == "__main__":
    main()
