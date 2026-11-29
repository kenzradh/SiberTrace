"""Offline benchmark metric helpers; undefined denominators return None."""


def metrics(*, tp: int, fp: int, tn: int, fn: int) -> dict[str, float | int | None]:
    """Compute binary metrics; defined zero precision/recall yields F1=0."""
    if any(type(value) is not int or value < 0 for value in (tp, fp, tn, fn)):
        raise ValueError("confusion counts must be non-negative integers")
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = (2 * precision * recall / (precision + recall)
          if precision is not None and recall is not None and precision + recall
          else 0.0 if precision == 0 and recall == 0 else None)
    return {
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "precision": precision, "recall": recall, "f1": f1,
        "fpr": fp / (fp + tn) if fp + tn else None,
        "fnr": fn / (fn + tp) if fn + tp else None,
    }
