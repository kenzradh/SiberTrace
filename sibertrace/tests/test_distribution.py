from pathlib import Path
import tomllib


def test_distribution_includes_runtime_assets():
    root = Path(__file__).resolve().parents[2]
    config = tomllib.loads((root / "pyproject.toml").read_text())
    packages = config["tool"]["setuptools"]
    assert "frontend" in packages["packages"]["find"]["include"]
    assert "alembic.ini" in packages["package-data"]["sibertrace"]
    assert set(packages["package-data"]["frontend"]) >= {"*.html", "*.js", "*.css"}


def test_audit_release_version_matches_package():
    from sibertrace import __version__
    root = Path(__file__).resolve().parents[2]
    config = tomllib.loads((root / "pyproject.toml").read_text())
    assert config["project"]["version"] == __version__ == "1.0.0rc1"
