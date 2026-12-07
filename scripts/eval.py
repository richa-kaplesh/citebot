"""Evaluate the demo bots: the reliability numbers behind "Answers you can verify".

For every question in demo/golden/<bot>.json it measures:
- recall@k: the expected file + page is among the retrieved chunks that pass MIN_RELEVANCE;
- refusal accuracy: out-of-scope questions (`should_refuse: true`) get the fallback;
- false refusals: in-scope questions that wrongly got the fallback;
- citation validity: every [n] in an LLM answer points at a provided chunk, and each
  answered reply cites at least one (needs GROQ_API_KEY);
- average latency per question.

It also sweeps MIN_RELEVANCE thresholds (retrieval only) to help pick a good value.
Results are printed and written to data/eval_report.md. Chats are not logged.

Usage:
    python scripts/seed_demos.py            # once, to create the demo bots
    python scripts/eval.py                  # full eval (uses Groq if GROQ_API_KEY is set)
    python scripts/eval.py --retrieval-only # no LLM calls
    python scripts/eval.py --min-relevance 0.5
"""

import argparse
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # make `app` importable

import groq  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.rag import generator  # noqa: E402
from app.rag.retriever import RetrievedChunk, retrieve  # noqa: E402

GOLDEN_DIR = ROOT / "demo" / "golden"
SWEEP_THRESHOLDS = [round(0.30 + 0.05 * step, 2) for step in range(9)]  # 0.30 .. 0.70


@dataclass
class QuestionResult:
    question: str
    should_refuse: bool
    scored_chunks: list[RetrievedChunk]  # top-k with scores, before the threshold
    expected: tuple[str, int] | None
    refused: bool = False
    retrieval_hit: bool = False
    citations_valid: bool | None = None  # None when the LLM was not called
    latency_ms: int = 0


@dataclass
class BotReport:
    slug: str
    results: list[QuestionResult] = field(default_factory=list)

    def in_scope(self) -> list[QuestionResult]:
        return [r for r in self.results if not r.should_refuse]

    def out_of_scope(self) -> list[QuestionResult]:
        return [r for r in self.results if r.should_refuse]


def percent(part: int, whole: int) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "n/a"


def page_hit(chunks: list[RetrievedChunk], expected: tuple[str, int]) -> bool:
    return any((chunk.filename, chunk.page) == expected for chunk in chunks)


def raw_citations_valid(raw_answer: str, chunk_count: int) -> bool:
    """True if the reply cites at least one passage and every [n] is in 1..chunk_count."""
    numbers = [
        int(number)
        for match in generator.CITATION_MARKER.finditer(raw_answer)
        for number in match.group(1).split(",")
    ]
    return bool(numbers) and all(1 <= n <= chunk_count for n in numbers)


def call_llm_with_retry(messages: list[dict], attempts: int = 6) -> str:
    """Groq's free tier allows ~8k tokens/minute, so wait and retry when rate-limited."""
    for attempt in range(1, attempts + 1):
        try:
            return generator.call_llm(messages)
        except groq.RateLimitError:
            if attempt == attempts:
                raise
            print(f"  rate-limited by Groq, waiting 15 s (attempt {attempt}/{attempts})")
            time.sleep(15)
    return ""


def evaluate_question(bot_id: str, item: dict, threshold: float, use_llm: bool) -> QuestionResult:
    settings = get_settings()
    started = time.perf_counter()
    scored = retrieve(bot_id, item["question"], settings.top_k, min_relevance=0.0)
    passing = [chunk for chunk in scored if chunk.score >= threshold]
    should_refuse = bool(item.get("should_refuse"))
    expected = None if should_refuse else (item["expected_filename"], int(item["expected_page"]))

    result = QuestionResult(item["question"], should_refuse, scored, expected)
    result.retrieval_hit = bool(expected) and page_hit(passing, expected)
    if not passing:
        result.refused = True  # the real pipeline skips the LLM here
    elif use_llm:
        raw_answer = call_llm_with_retry(generator.build_messages(item["question"], passing, history=[]))
        result.refused = generator.is_fallback(raw_answer)
        if not result.refused:
            result.citations_valid = raw_citations_valid(raw_answer, len(passing))
    result.latency_ms = int((time.perf_counter() - started) * 1000)
    return result


def evaluate_bot(slug: str, bot_id: str, threshold: float, use_llm: bool, delay: float) -> BotReport:
    golden = json.loads((GOLDEN_DIR / f"{slug}.json").read_text(encoding="utf-8"))
    report = BotReport(slug)
    for item in golden["questions"]:
        report.results.append(evaluate_question(bot_id, item, threshold, use_llm))
        if use_llm and delay:
            time.sleep(delay)  # stay under Groq's free-tier rate limit
    return report


def summary_row(report: BotReport, use_llm: bool) -> list[str]:
    in_scope, out_of_scope = report.in_scope(), report.out_of_scope()
    answered = [r for r in in_scope + out_of_scope if r.citations_valid is not None]
    latency = sum(r.latency_ms for r in report.results) / max(len(report.results), 1)
    return [
        report.slug,
        percent(sum(r.retrieval_hit for r in in_scope), len(in_scope)),
        percent(sum(r.refused for r in out_of_scope), len(out_of_scope)),
        percent(sum(r.refused for r in in_scope), len(in_scope)),
        percent(sum(bool(r.citations_valid) for r in answered), len(answered)) if use_llm else "n/a (no LLM)",
        f"{latency:.0f} ms",
    ]


def sweep_rows(reports: list[BotReport]) -> list[list[str]]:
    """Recall and refusal accuracy for each threshold, from the stored scores (no new calls)."""
    in_scope = [r for report in reports for r in report.in_scope()]
    out_of_scope = [r for report in reports for r in report.out_of_scope()]
    rows = []
    for threshold in SWEEP_THRESHOLDS:
        hits = sum(page_hit([c for c in r.scored_chunks if c.score >= threshold], r.expected) for r in in_scope)
        refusals = sum(all(c.score < threshold for c in r.scored_chunks) for r in out_of_scope)
        false_refusals = sum(all(c.score < threshold for c in r.scored_chunks) for r in in_scope)
        rows.append([
            f"{threshold:.2f}",
            percent(hits, len(in_scope)),
            percent(refusals, len(out_of_scope)),
            percent(false_refusals, len(in_scope)),
        ])
    return rows


def misses(reports: list[BotReport]) -> list[str]:
    lines = []
    for report in reports:
        for r in report.results:
            top = ", ".join(f"p{c.page}:{c.score:.2f}" for c in r.scored_chunks[:3])
            if r.should_refuse and not r.refused:
                what = "answered out-of-scope" if r.citations_valid is not None else "out-of-scope passed the threshold (LLM must refuse)"
                lines.append(f"- [{report.slug}] {what}: \"{r.question}\" (top: {top})")
            elif not r.should_refuse and r.refused and r.retrieval_hit:
                lines.append(f"- [{report.slug}] wrongly refused (right page was retrieved): \"{r.question}\"")
            elif not r.should_refuse and not r.retrieval_hit:
                lines.append(f"- [{report.slug}] missed page {r.expected[1]}: \"{r.question}\" (top: {top})")
            elif r.citations_valid is False:
                lines.append(f"- [{report.slug}] invalid or missing citations: \"{r.question}\"")
    return lines


def markdown_table(headers: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def build_report(reports: list[BotReport], threshold: float, use_llm: bool) -> str:
    settings = get_settings()
    summary = markdown_table(
        ["Bot", f"Recall@{settings.top_k}", "Refusal accuracy", "False refusals", "Citation validity", "Avg latency"],
        [summary_row(report, use_llm) for report in reports],
    )
    sweep = markdown_table(
        ["MIN_RELEVANCE", "Recall", "Refusal accuracy", "False refusals"], sweep_rows(reports)
    )
    problem_lines = misses(reports) or ["- None"]
    mode = f"LLM: {settings.groq_model}" if use_llm else "retrieval only (no LLM calls)"
    return "\n\n".join([
        "# CiteBot evaluation report",
        f"Mode: {mode}. MIN_RELEVANCE = {threshold}. TOP_K = {settings.top_k}. Embeddings: {settings.embed_model}.",
        "## Summary",
        summary,
        "## Threshold sweep (retrieval only)",
        "Pick the MIN_RELEVANCE with high recall and high refusal accuracy, then set it in `.env`.",
        sweep,
        "## Problems",
        "\n".join(problem_lines),
    ]) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate the CiteBot demo bots.")
    parser.add_argument("--min-relevance", type=float, help="Override MIN_RELEVANCE for this run")
    parser.add_argument("--retrieval-only", action="store_true", help="Skip LLM calls")
    parser.add_argument("--delay", type=float, default=2.0, help="Seconds between LLM calls (rate limits)")
    args = parser.parse_args()

    settings = get_settings()
    keys_path = settings.data_path / "demo_keys.json"
    if not keys_path.exists():
        sys.exit("No demo bots found. Run: python scripts/seed_demos.py")
    demo_bots = json.loads(keys_path.read_text(encoding="utf-8"))

    threshold = args.min_relevance if args.min_relevance is not None else settings.min_relevance
    use_llm = not args.retrieval_only and bool(settings.groq_api_key)
    if not args.retrieval_only and not use_llm:
        print("GROQ_API_KEY is not set: running retrieval-only (citation validity is skipped).\n")

    reports = []
    for slug, info in demo_bots.items():
        print(f"Evaluating {slug}...")
        reports.append(evaluate_bot(slug, info["bot_id"], threshold, use_llm, args.delay))

    report = build_report(reports, threshold, use_llm)
    output = settings.data_path / "eval_report.md"
    output.write_text(report, encoding="utf-8")
    print("\n" + report)
    print(f"Report written to {output}")


if __name__ == "__main__":
    main()
