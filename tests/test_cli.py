import json

from pyconsent.cli import main


def test_validate_and_evaluate(tmp_path, raw, capsys):
    good = tmp_path / "good.json"
    good.write_text(json.dumps(raw))
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(dict(raw, status="maybe")))
    assert main(["validate", str(good)]) == 0
    assert main(["validate", str(good), str(bad)]) == 1
    assert main(["evaluate", str(good), "--purpose", "analytics"]) == 0
    assert main(["evaluate", str(good), "--purpose", "personalization"]) == 1
    out = capsys.readouterr().out
    assert '"reason": "purpose_denied"' in out


def test_vectors_path(capsys):
    assert main(["vectors", "--path"]) == 0
    assert capsys.readouterr().out.strip().endswith("evaluate.v1.json")
