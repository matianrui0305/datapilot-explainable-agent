from pathlib import Path


def test_packaging_script_excludes_private_runtime_data():
    script = (Path(__file__).resolve().parents[2] / "package_submission.py").read_text(encoding="utf-8")
    assert '".venv"' in script
    assert '"node_modules"' in script
    assert '"secrets"' in script
    assert "backend/.env.example" in script
