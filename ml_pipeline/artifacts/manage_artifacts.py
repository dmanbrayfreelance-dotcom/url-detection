"""Verify, package, and inspect reproducible TrackPhish runtime artifacts.

Tracks external checkpoints, ONNX models, static/PCA embeddings, processed
datasets, and Chrome extension WASM assets against `artifact_checksums.json`
without committing multi-megabyte binaries to Git history.
"""
import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
MANIFEST_PATH = Path(__file__).resolve().parent / "reports" / "artifact_checksums.json"


def sha256_file(path: Path) -> str:
    """Compute hex SHA-256 digest in fixed chunks to keep memory usage bounded."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_manifest(manifest_path: Path = MANIFEST_PATH) -> int:
    """Verify every artifact listed in artifact_checksums.json exists and matches SHA-256."""
    if not manifest_path.exists():
        print(f"ERROR: Checksum manifest missing: {manifest_path}", file=sys.stderr)
        return 1

    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    total, ok, missing, mismatch = 0, 0, [], []
    for group, entries in data.items():
        for item in entries:
            total += 1
            rel = item["path"]
            target = ROOT_DIR / rel
            if not target.is_file():
                missing.append(rel)
                continue
            actual = sha256_file(target)
            if actual != item["sha256"]:
                mismatch.append((rel, item["sha256"], actual))
            else:
                ok += 1

    print(f"Verified {ok}/{total} artifacts from {manifest_path.relative_to(ROOT_DIR)}")
    if missing:
        print(f"MISSING ({len(missing)}): " + ", ".join(missing), file=sys.stderr)
    if mismatch:
        for rel, exp, got in mismatch:
            print(f"MISMATCH {rel}: expected {exp}, got {got}", file=sys.stderr)
    return 0 if (ok == total and not missing and not mismatch) else 1


def pack_bundle(output_zip: Path, manifest_path: Path = MANIFEST_PATH) -> int:
    """Package all external distribution artifacts into a single archive for release hosting."""
    if verify_manifest(manifest_path) != 0:
        print("Aborting bundle creation: manifest verification failed.", file=sys.stderr)
        return 1

    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.write(manifest_path, arcname=str(manifest_path.relative_to(ROOT_DIR)))
        for entries in data.values():
            for item in entries:
                rel = item["path"]
                zf.write(ROOT_DIR / rel, arcname=rel)

    size_mb = output_zip.stat().st_size / (1024 * 1024)
    print(f"Created {output_zip} ({size_mb:.2f} MB, SHA-256={sha256_file(output_zip)})")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="TrackPhish external artifact verifier and packager.")
    parser.add_argument("--verify", action="store_true", help="Verify local artifacts against SHA-256 manifest.")
    parser.add_argument("--pack", type=Path, default=None, help="Write distributable zip archive outside Git.")
    args = parser.parse_args()

    if args.pack is not None:
        raise SystemExit(pack_bundle(args.pack))
    if args.verify or args.pack is None:
        raise SystemExit(verify_manifest())


if __name__ == "__main__":
    main()
