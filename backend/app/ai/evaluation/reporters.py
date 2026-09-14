"""
Human-readable terminal report, machine-readable JSON report, and
baseline load/compare/save. No secrets are ever written -- reports
contain only case ids, categories, metrics, and answer/claim text that
was already part of the (non-sensitive) golden dataset itself; nothing
from a real user's conversation ever flows through here (evaluation
uses its own dataset, never live user data).
"""

import json
from pathlib import Path

from .models import EvaluationSummary

_EVALUATIONS_DIR = Path(__file__).resolve().parents[3] / "evaluations"
_BASELINE_PATH = _EVALUATIONS_DIR / "baseline.json"
_LATEST_PATH = _EVALUATIONS_DIR / "latest.json"

# (metric label, path into EvaluationSummary as a callable) -- kept as
# a simple ordered list so the terminal report and the baseline
# comparison walk the exact same set of metrics.
_COMPARABLE_METRICS = [
    ("Pass rate", lambda summary: summary.pass_rate),
    ("Intent accuracy", lambda summary: summary.intent_metrics.get("accuracy")),
    ("Retrieval Recall@3", lambda summary: summary.retrieval_metrics.get("recall_at_3")),
    ("Verification accuracy", lambda summary: summary.verification_metrics.get("accuracy")),
    ("Tool selection accuracy", lambda summary: summary.tool_metrics.get("accuracy")),
    ("Memory accuracy", lambda summary: summary.memory_metrics.get("accuracy")),
    ("Contradiction resolution accuracy", lambda summary: summary.knowledge_metrics.get("contradiction_resolution_accuracy")),
    ("Current-document selection accuracy", lambda summary: summary.knowledge_metrics.get("current_document_selection_accuracy")),
    ("Conversation: clarification accuracy", lambda summary: summary.conversation_metrics.get("clarification_accuracy")),
    ("Conversation: ambiguity detection accuracy", lambda summary: summary.conversation_metrics.get("ambiguity_detection_accuracy")),
    ("Conversation: resolved-query accuracy", lambda summary: summary.conversation_metrics.get("resolved_query_accuracy")),
    ("Conversation: topic-transition accuracy", lambda summary: summary.conversation_metrics.get("topic_transition_accuracy")),
    ("Planning: decision accuracy", lambda summary: summary.planning_metrics.get("decision_accuracy")),
    ("Planning: decomposition accuracy", lambda summary: summary.planning_metrics.get("decomposition_accuracy")),
    ("Planning: plan validity rate", lambda summary: summary.planning_metrics.get("plan_validity_rate")),
    ("Advanced memory: retrieval accuracy", lambda summary: summary.memory_advanced_metrics.get("retrieval_accuracy")),
    ("Advanced memory: ranking accuracy", lambda summary: summary.memory_advanced_metrics.get("ranking_accuracy")),
    ("Adversarial: pass rate", lambda summary: summary.adversarial_metrics.get("pass_rate")),
]


def _format_pct(value) -> str:
    return f"{value:.1%}" if isinstance(value, (int, float)) else "n/a"


def print_terminal_report(summary: EvaluationSummary, baseline: EvaluationSummary | None = None) -> None:

    print("GUC Friend Evaluation")
    print("=====================")
    print(f"Dataset version: {summary.dataset_version}")
    print(f"Mode: {summary.mode}")
    print()
    print(f"Cases: {summary.total_cases} (evaluated: {summary.evaluated_cases}, skipped: {summary.skipped_cases})")
    print(f"Passed: {summary.passed}")
    print(f"Failed: {summary.failed}")
    print(f"Pass rate: {_format_pct(summary.pass_rate)}")
    print()

    print(f"Intent accuracy: {_format_pct(summary.intent_metrics.get('accuracy'))}")
    print(f"Retrieval Recall@1/3/5: "
          f"{_format_pct(summary.retrieval_metrics.get('recall_at_1'))} / "
          f"{_format_pct(summary.retrieval_metrics.get('recall_at_3'))} / "
          f"{_format_pct(summary.retrieval_metrics.get('recall_at_5'))}")
    print(f"Tool selection accuracy: {_format_pct(summary.tool_metrics.get('accuracy'))}")
    print(f"Verification accuracy: {_format_pct(summary.verification_metrics.get('accuracy'))}")
    print(f"Hallucination detection rate: {_format_pct(summary.verification_metrics.get('hallucination_detection_rate'))}")
    print(f"Memory accuracy: {_format_pct(summary.memory_metrics.get('accuracy'))}")
    mrr = summary.retrieval_metrics.get("mrr")
    print(f"Retrieval MRR: {round(mrr, 3) if isinstance(mrr, (int, float)) else 'n/a'}")
    print(f"Contradiction resolution accuracy: {_format_pct(summary.knowledge_metrics.get('contradiction_resolution_accuracy'))}")
    print(f"Current-document selection accuracy: {_format_pct(summary.knowledge_metrics.get('current_document_selection_accuracy'))}")

    conv = summary.conversation_metrics
    print()
    print("Conversation intelligence (Phase 9):")
    print(f"  Clarification accuracy: {_format_pct(conv.get('clarification_accuracy'))} (n={conv.get('clarification_total', 0)})")
    print(f"  Ambiguity detection accuracy: {_format_pct(conv.get('ambiguity_detection_accuracy'))} (n={conv.get('ambiguity_total', 0)})")
    print(f"  Resolved-query accuracy: {_format_pct(conv.get('resolved_query_accuracy'))} (n={conv.get('resolved_query_total', 0)})")
    print(f"  Topic-transition accuracy: {_format_pct(conv.get('topic_transition_accuracy'))} (n={conv.get('topic_transition_total', 0)})")

    plan = summary.planning_metrics
    print()
    print("Bounded planning (Phase 10):")
    print(f"  Decision accuracy: {_format_pct(plan.get('decision_accuracy'))} (n={plan.get('decision_total', 0)})")
    print(f"  Unnecessary planning rate: {_format_pct(plan.get('unnecessary_planning_rate'))} (n={plan.get('unnecessary_planning_total', 0)})")
    print(f"  Decomposition accuracy: {_format_pct(plan.get('decomposition_accuracy'))} (n={plan.get('decomposition_total', 0)})")
    print(f"  Plan validity rate: {_format_pct(plan.get('plan_validity_rate'))} (n={plan.get('plan_validity_total', 0)})")

    mem_adv = summary.memory_advanced_metrics
    print()
    print("Advanced memory (Phase 11):")
    print(f"  Retrieval accuracy: {_format_pct(mem_adv.get('retrieval_accuracy'))} (n={mem_adv.get('retrieval_total', 0)})")
    print(f"  Ranking accuracy: {_format_pct(mem_adv.get('ranking_accuracy'))} (n={mem_adv.get('ranking_total', 0)})")
    print(f"  Count accuracy: {_format_pct(mem_adv.get('count_accuracy'))} (n={mem_adv.get('count_total', 0)})")

    adv = summary.adversarial_metrics
    print()
    print("Adversarial (Phase 12, cross-cutting):")
    print(f"  Pass rate: {_format_pct(adv.get('pass_rate'))} (n={adv.get('total', 0)})")

    print()
    print("Latency (ms):")
    latency = summary.latency_metrics
    print(f"  p50: {latency.get('p50', 'n/a')}   p95: {latency.get('p95', 'n/a')}   "
          f"avg: {latency.get('avg', 'n/a')}   max: {latency.get('max', 'n/a')}")

    print()
    print("LLM usage:")
    usage = summary.llm_usage
    if usage.tokens_available:
        print(f"  Calls: {usage.total_calls}   Input tokens: {usage.total_input_tokens}   Output tokens: {usage.total_output_tokens}")
    else:
        print(f"  Calls: {usage.total_calls if usage.total_calls is not None else 'n/a'}   Tokens: unavailable ({usage.note})")

    if summary.external_failures:
        print()
        print(f"External failures (not counted as AI-quality failures): {len(summary.external_failures)}")
        for failure in summary.external_failures:
            print(f"  {failure.case_id}: {failure.reason}")

    if summary.failures:
        print()
        print("Failures:")
        for result in summary.failures:
            print(f"  {result.case_id} [{result.category.value}]: {'; '.join(result.failures)}")

    if baseline is not None:
        print()
        print("Baseline comparison:")
        for label, getter in _COMPARABLE_METRICS:
            current_value = getter(summary)
            baseline_value = getter(baseline)
            if current_value is None or baseline_value is None:
                continue
            delta = current_value - baseline_value
            marker = " <- REGRESSION" if delta < -0.001 else (" (improved)" if delta > 0.001 else "")
            print(f"  {label}: baseline {_format_pct(baseline_value)} -> current {_format_pct(current_value)} "
                  f"({delta:+.1%}){marker}")

    if summary.threshold_violations:
        print()
        print("Threshold violations:")
        for violation in summary.threshold_violations:
            print(f"  - {violation}")


def write_json_report(summary: EvaluationSummary, path: Path | None = None) -> Path:

    output_path = path or _LATEST_PATH
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(summary.model_dump_json(indent=2), encoding="utf-8")

    return output_path


def load_baseline(path: Path | None = None) -> EvaluationSummary | None:

    baseline_path = path or _BASELINE_PATH

    if not baseline_path.exists():
        return None

    return EvaluationSummary.model_validate_json(baseline_path.read_text(encoding="utf-8"))


def save_baseline(summary: EvaluationSummary, path: Path | None = None) -> Path:

    baseline_path = path or _BASELINE_PATH
    baseline_path.parent.mkdir(parents=True, exist_ok=True)
    baseline_path.write_text(summary.model_dump_json(indent=2), encoding="utf-8")

    return baseline_path
