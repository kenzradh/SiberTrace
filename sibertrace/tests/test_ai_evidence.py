import pytest

from sibertrace.nalar import classify


@pytest.mark.parametrize("evidence", [[], ["kutipan palsu"], ["x" * 80 + " palsu"]])
def test_ai_without_matching_full_quote_cannot_change_score(evidence):
    args = dict(title="Fixture", meta_desc="", text="x" * 80,
                host="fixture.example", http_status=200)
    baseline = classify(**args)
    result = classify(**args, ai_result={"status": "sukses", "kategori": "judi_online",
        "keyakinan": 0.99, "provider": "echo", "evidence": evidence})
    assert result.total == baseline.total
    assert result.ai_diterapkan is False
