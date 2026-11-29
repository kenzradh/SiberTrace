from sibertrace.intelligence_fusion_spike import fuse


def test_correlated_evidence_from_same_family_counts_once():
    result = fuse([
        {"evidence_id": "ev-1", "source_id": "src-a", "source_family": "feed-x",
         "relationship": 0.7, "source_reliability": 0.8, "freshness": 0.9},
        {"evidence_id": "ev-2", "source_id": "src-b", "source_family": "feed-x",
         "relationship": 0.8, "source_reliability": 0.9, "freshness": 0.7},
    ])

    assert result.relationship_heuristic_score == 0.648
    assert result.independent_families == 1
    assert result.human_review_required is True


def test_official_verification_and_review_remain_unknown_without_record():
    result = fuse([{
        "evidence_id": "ev-1", "source_id": "src-a", "source_family": "manual",
        "relationship": 0.4, "source_reliability": 0.5, "freshness": 0.6,
    }])

    assert result.official_verification == "unknown"
    assert result.human_review_status == "unknown"
    assert result.abstain is True
    assert result.explanation["supporting_evidence_ids"] == ["ev-1"]
    assert result.explanation["provenance"] == [{
        "evidence_id": "ev-1", "source_id": "src-a", "source_family": "manual",
        "source_reference": "", "observed_at": "", "content_hash": "",
    }]


def test_same_evidence_id_with_conflicting_value_is_not_counted():
    observation = {
        "evidence_id": "ev-1", "source_id": "src-a", "source_family": "feed-x",
        "relationship": 0.7, "source_reliability": 0.8, "freshness": 0.9,
    }

    result = fuse([observation, dict(observation, relationship=1.0)])

    assert result.relationship_heuristic_score == 0.0
    assert result.explanation["supporting_evidence_ids"] == []
    assert result.duplicate_evidence_ids == []
    assert result.conflicting_evidence_ids == ["ev-1"]
    assert result.score_semantics == "heuristic_not_calibrated_probability"
    assert result.abstain is True


def test_conflict_seen_after_identical_duplicate_is_order_invariant():
    first = {
        "evidence_id": "ev-1", "source_id": "src-a", "source_family": "family-a",
        "relationship": 0.7, "source_reliability": 0.8, "freshness": 0.9,
    }
    conflict = dict(first, source_id="src-b")
    independent = {
        "evidence_id": "ev-2", "source_id": "src-c", "source_family": "family-c",
        "relationship": 0.4, "source_reliability": 0.5, "freshness": 0.6,
    }

    assert fuse([first, dict(first), conflict, independent]) == fuse(
        [independent, conflict, dict(first), first])


def test_conflicting_evidence_id_is_excluded_and_reported_order_independently():
    first = {
        "evidence_id": "ev-shared", "source_id": "src-a", "source_family": "family-a",
        "relationship": 0.9, "source_reliability": 0.9, "freshness": 0.9,
    }
    conflict = dict(first, source_id="src-b", source_family="family-b", relationship=0.1)
    independent = {
        "evidence_id": "ev-other", "source_id": "src-c", "source_family": "family-c",
        "relationship": 0.4, "source_reliability": 0.5, "freshness": 0.6,
    }

    forward = fuse([first, conflict, independent])
    reverse = fuse([independent, conflict, first])

    assert forward == reverse
    assert forward.conflicting_evidence_ids == ["ev-shared"]
    assert forward.duplicate_evidence_ids == []
    assert forward.explanation["supporting_evidence_ids"] == ["ev-other"]
    assert forward.abstain is True
    assert "conflicting evidence excluded" in forward.uncertainty
    assert forward.relationship_heuristic_score == 0.12


def test_identical_duplicate_evidence_is_not_a_conflict():
    observation = {
        "evidence_id": "ev-1", "source_id": "src-a", "source_family": "family-a",
        "relationship": 0.7, "source_reliability": 0.8, "freshness": 0.9,
    }

    result = fuse([observation, dict(observation)])

    assert result.duplicate_evidence_ids == ["ev-1"]
    assert result.conflicting_evidence_ids == []
    assert result.relationship_heuristic_score == 0.504


def test_zero_precision_and_recall_have_defined_zero_f1():
    from sibertrace.benchmark_metrics_spike import metrics

    assert metrics(tp=0, fp=4, tn=3, fn=2)["f1"] == 0.0
    assert metrics(tp=0, fp=0, tn=3, fn=2)["precision"] is None
    assert metrics(tp=0, fp=0, tn=3, fn=2)["recall"] == 0.0
    assert metrics(tp=0, fp=0, tn=0, fn=0)["f1"] is None
    assert metrics(tp=0, fp=4, tn=3, fn=2)["fpr"] == 4 / 7
    assert metrics(tp=0, fp=0, tn=3, fn=2)["fnr"] == 1.0


def test_invalid_confidence_input_is_rejected():
    try:
        fuse([{
            "evidence_id": "ev-1", "source_id": "src-a", "source_family": "feed-x",
            "relationship": 1.1, "source_reliability": 0.8, "freshness": 0.9,
        }])
    except ValueError as exc:
        assert "relationship" in str(exc)
    else:
        raise AssertionError("out-of-range confidence accepted")


def test_classification_score_is_explicitly_heuristic():
    result = fuse([], classification_heuristic_score=0.8)

    assert result.classification_heuristic_score == 0.8
    assert result.score_semantics == "heuristic_not_calibrated_probability"
