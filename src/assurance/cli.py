"""Command line interface: `uv run assurance <command>`. Provisioning, deployment and cleanup are azd."""

import argparse
import asyncio
import json
import shutil
import subprocess

from pathlib import Path

from . import documents, evaluation, isolation, ledger, llm, preparation, search, telemetry, workflow
from .config import settings
from .console import banner, say
from .decision import decide
from .documents import DRAFT_PATH


def show(value) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False, default=str))


def run(coroutine):
    """Run a coroutine and close the shared async credential on the same event loop."""
    async def main():
        try:
            return await coroutine
        finally:
            await llm.credential().close()
            llm.credential.cache_clear()
    return asyncio.run(main())


def require(condition, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _probe(name: str, fn) -> bool:
    try:
        fn()
    except Exception as exc:  # report every failing prerequisite, not only the first
        say(f"[CHECK] {name}: FAILED ({type(exc).__name__}: {str(exc)[:200]})")
        return False
    say(f"[CHECK] {name}: ok")
    return True


# ---------------------------------------------------------------- commands

def check(args) -> None:
    missing = [k for k, v in vars(settings()).items() if v in ("", None)]
    probes = {
        "Azure CLI and azd installed": lambda: require(shutil.which("az") and shutil.which("azd"), "install az and azd"),
        "Azure CLI login": lambda: subprocess.run([shutil.which("az"), "account", "show", "-o", "none"], check=True),
        "azd environment values": lambda: require(not missing, f"missing {missing}; run `azd up`"),
        "Table Storage data plane": ledger.list_runs,
        "AI Search reference index": lambda: search.count(search.REFERENCE),
        "AI Search draft index": lambda: search.count(search.DRAFT),
        "Retrieval scopes": lambda: require(all((c := search.scope_configuration()).values()), str(c)),
        "Microsoft-Decision-1.1": lambda: run(decide("check", "ok", {"q": {
            "type": "choice", "instructions": "Pick a.", "criteria": {"a": "a", "b": "b"}}})),
    }
    results = [_probe(name, fn) for name, fn in probes.items()]
    say("[CHECK] all prerequisites met" if all(results) else "[CHECK] some prerequisites failed")


def generate_docs(args) -> None:
    for path in documents.generate():
        say(f"[DOCS] {path}")


def ingest(args) -> None:
    """Incremental: only added or changed reference documents are chunked, enriched and embedded."""
    search.create_pipeline()
    say(f"[INGEST] Pipelines defined: {search.REFERENCE.index}, {search.DRAFT.index}; "
        f"Foundry IQ knowledge base over {search.REFERENCE.index} only")
    record = preparation.prepare_reference(echo=say)
    say(f"[INGEST] Reference {'reused, nothing to ingest' if record['reference_reused'] else 'updated'} "
        f"in {record['reference_seconds']}s: {record['reference_changes']}")


def reset(args) -> None:
    """Full reset: delete both indexes (and their chunks), pipelines and blobs, then rebuild the reference.
    Resetting an indexer alone would leave stale chunks in its index."""
    require(args.yes, "full reset deletes both indexes; pass --yes")
    search.delete_pipeline()
    ledger.release_draft_lock()
    say("[RESET] Knowledge base, indexers, skillsets, data sources, indexes and blobs deleted")
    ingest(args)


def inspect_index(args) -> None:
    for scope in (search.REFERENCE, search.DRAFT):
        if getattr(args, "scope", "both") in (scope.name, "both"):
            chunks = search.indexed_chunks(scope)
            say(f"[{scope.index}] {len(chunks)} chunk(s)")
            for c in chunks:
                print(f"  {c['document_id']:<42} v{c['document_version']:<4} #{c['ordinal']:<2} "
                      f"{c['approval_status']:<10} {c['content_category'] or '':<19} "
                      f"{c.get('category_confidence') or 0:.2f}  {c.get('review_run_id') or '':<22} | {c['section']}")


def compare_retrieval(args) -> None:
    async def both():
        return {b: await search.retrieve_reference(args.query, args.period, args.top, b)
                for b in ("foundry-iq", "search")}
    for backend, results in run(both()).items():
        say(f"[RETRIEVE] {backend}: {len(results)} passage(s)")
        for e in results:
            print(f"    {e.score:6.2f}  {e.location}  {' '.join(e.content.split())[:90]}")


def review(args) -> None:
    run(workflow.review(Path(args.draft), run_id=args.resume, concurrency=args.concurrency, echo=say))


def runs(args) -> None:
    for r in ledger.list_runs():
        print(f"{r['RowKey']:<24} {r.get('status', ''):<18} claims={r.get('claim_count', '?'):<4} "
              f"{r.get('started_at', '')[:19]}  {(r.get('gate') or {}).get('execution_status', '')}")


def claims(args) -> None:
    for c in ledger.claims(args.run_id):
        print(f"{c['claim_id']:<15} {c['classification']:<24} {c.get('status', ''):<10} "
              f"{c.get('verdict') or '':<15} {c['original_statement'][:70]}")


def skill(args) -> None:
    cases = {c["id"]: c for c in evaluation.load(args.name)}
    case = cases.get(args.case) or next(iter(cases.values()))
    say(f"[SKILL] {args.name} {evaluation.version(args.name)} on golden case {case['id']}")
    show(run(evaluation.SKILLS[args.name][1](case)))


def evaluate(args) -> None:
    telemetry.setup()
    names = [*evaluation.SKILLS, "end-to-end", "mutation", "isolation"] if args.name == "all" else [args.name]
    for name in names:
        if name == "isolation":
            result = run(isolation.run(echo=say))
        elif name == "end-to-end":
            result = run(evaluation.end_to_end(echo=say))
        elif name == "mutation":
            result = run(evaluation.mutation_testing())
        else:
            result = run(evaluation.evaluate(name))
        say(f"[EVAL] {name}: {json.dumps(result['metrics'])}")
    telemetry.shutdown()


def demo(args) -> None:
    generate_docs(args)
    ingest(args)
    inspect_index(args)
    review(args)


def main() -> None:
    parser = argparse.ArgumentParser(prog="assurance", description=__doc__)
    commands = parser.add_subparsers(required=True)

    def command(name, fn, help):
        sub = commands.add_parser(name, help=help)
        sub.set_defaults(fn=fn)
        return sub

    command("check", check, "check prerequisites, configuration and data-plane access")
    command("generate-docs", generate_docs, "generate the synthetic reference and draft documents")
    command("ingest", ingest, "define both pipelines; ingest only changed reference material")
    command("reset", reset, "delete and rebuild both indexes (full reset)").add_argument("--yes", action="store_true")
    command("inspect-index", inspect_index, "show enriched search documents").add_argument(
        "--scope", choices=["reference", "draft", "both"], default="both")
    sub = command("compare-retrieval", compare_retrieval, "query both retrieval backends")
    sub.add_argument("query")
    sub.add_argument("--period", default=None)
    sub.add_argument("--top", type=int, default=5)
    for name, fn in (("review", review), ("demo", demo)):
        sub = command(name, fn, "start a disclosure review" if name == "review" else "run the complete demonstration")
        sub.add_argument("--resume", metavar="RUN_ID", default=None, help="resume an interrupted run")
        sub.add_argument("--concurrency", type=int, default=4)
        sub.add_argument("--draft", default=str(DRAFT_PATH), help="draft DOCX to review")
    command("runs", runs, "list review runs")
    command("claims", claims, "show claim status for a run").add_argument("run_id")
    sub = command("skill", skill, "run one skill on a golden case")
    sub.add_argument("name", choices=list(evaluation.SKILLS))
    sub.add_argument("--case", default=None)
    command("eval", evaluate, "evaluate a skill, all skills, end-to-end, mutation or isolation").add_argument(
        "name", choices=[*evaluation.SKILLS, "all", "end-to-end", "mutation", "isolation"])
    args = parser.parse_args()
    if args.fn in (review, demo, evaluate):
        banner(f"evaluation: {args.name}" if args.fn is evaluate else "disclosure review")
    args.fn(args)


if __name__ == "__main__":
    main()
