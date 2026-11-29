"""Build source audit snapshot using allowlist, never workspace recursion."""
import hashlib
import json
from pathlib import Path
import zipfile


def main():
    root = Path(__file__).resolve().parents[2]
    names = {"README.md", "pyproject.toml", ".env.example", ".gitignore",
             "AUDIT-IMPLEMENTASI.md", "HASIL-PENGUJIAN.md", "PROGRES.md", "CHANGELOG.md",
             "docs/RELEASE-OFFLINE-RC1.md"}
    for pattern in ("sibertrace/*.py", "sibertrace/routers/*.py", "sibertrace/alembic.ini", "sibertrace/alembic/*.py",
                    "sibertrace/alembic/*.mako", "sibertrace/alembic/versions/*.py",
                    "sibertrace/data/fixtures/*.json", "sibertrace/tests/*.py",
                    "sibertrace/tests/*.mjs", "frontend/*.html", "frontend/*.js", "frontend/*.css"):
        names.update(str(path.relative_to(root)) for path in root.glob(pattern))
    names.update("docs/" + name for name in (
        "AI-9ROUTER.md", "ARSITEKTUR-AI.md", "ARSITEKTUR-INVESTIGASI.md",
        "BACKUP-RESTORE.md",
        "LACAK.md", "OPERASI.md", "OPERASIONAL-TIM.md", "PANTAU.md",
        "PERFORMA.md", "RINTIS.md", "ROADMAP-HACKATHON.md", "STATUS-FITUR.md",
        "TILIK.md",
        "STRATEGI-KOMPETISI.md", "STRATEGI-SUMBER-DATA.md", "SECURITY-FINDINGS.md",
        "REMEDIATION.md", "AUTHORIZATION.md", "DEPENDENCY-ENVIRONMENT.md"))
    names = sorted(name for name in names if (root / name).is_file())
    for name in names:
        path = root / name
        assert not path.is_symlink(), name
        assert path.resolve().is_relative_to(root), name
        assert not any(part in {"__pycache__", ".git", "evidence"} for part in path.parts), name
        assert path.suffix not in {".db", ".sqlite3", ".pyc", ".zip"}, name
    manifest = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in names}
    destination = root / "dist" / "sibertrace-audit-v1.0.0rc1.zip"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in names:
            archive.write(root / name, name)
        archive.writestr("MANIFEST.sha256.json", json.dumps(manifest, indent=2) + "\n")
        archive.writestr("AUDIT-SNAPSHOT.txt", "Audit source snapshot; acceptance incomplete. Read docs/REMEDIATION.md.\n")
    with zipfile.ZipFile(destination) as archive:
        assert archive.testzip() is None
        assert set(archive.namelist()) == set(names) | {"MANIFEST.sha256.json", "AUDIT-SNAPSHOT.txt"}
        for name, digest in manifest.items():
            assert hashlib.sha256(archive.read(name)).hexdigest() == digest, name
    digest = hashlib.sha256(destination.read_bytes()).hexdigest()
    destination.with_suffix(".zip.sha256").write_text(f"{digest}  {destination.name}\n")
    print(f"{len(names)} source/document files; manifest verified; SHA256 {digest}")


if __name__ == "__main__":
    main()
