"""
Loads and validates the golden evaluation dataset. The data itself
lives in golden_dataset.json (not hardcoded here) so it's easy to diff
and version independently of the loading/validation logic.
"""

import json
from pathlib import Path

from pydantic import ValidationError

from .models import EvaluationCase

_DATASET_PATH = Path(__file__).parent / "golden_dataset.json"


class DatasetError(Exception):
    """Raised when the golden dataset file is missing, malformed, or contains invalid/duplicate cases."""


def load_golden_dataset(path: Path | None = None) -> tuple[str, list[EvaluationCase]]:
    """
    Returns (dataset_version, cases). Every case is validated through
    EvaluationCase -- a malformed entry raises DatasetError rather than
    silently producing a partial dataset, since a quietly-shrunk dataset
    would make regression detection unreliable.
    """

    dataset_path = path or _DATASET_PATH

    if not dataset_path.exists():
        raise DatasetError(f"Golden dataset not found at {dataset_path}")

    try:
        raw = json.loads(dataset_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise DatasetError(f"Golden dataset is not valid JSON: {error}") from error

    if "dataset_version" not in raw or "cases" not in raw:
        raise DatasetError("Golden dataset must have 'dataset_version' and 'cases' keys.")

    dataset_version = raw["dataset_version"]
    cases = []
    seen_ids = set()

    for index, raw_case in enumerate(raw["cases"]):

        try:
            case = EvaluationCase(**raw_case)
        except ValidationError as error:
            case_id = raw_case.get("id", f"<index {index}>") if isinstance(raw_case, dict) else f"<index {index}>"
            raise DatasetError(f"Invalid evaluation case '{case_id}': {error}") from error

        if case.id in seen_ids:
            raise DatasetError(f"Duplicate evaluation case id: '{case.id}'")

        seen_ids.add(case.id)
        cases.append(case)

    if not cases:
        raise DatasetError("Golden dataset contains no cases.")

    return dataset_version, cases
