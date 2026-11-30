"""Command line interface: `uv run assurance <command>`. Provisioning, deployment and cleanup are azd."""

import argparse
import asyncio
import json
import shutil
import subprocess

from . import documents, evaluation, ledger, llm, search, telemetry, workflow
from .config import settings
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
        print(f"[CHECK] {name}: FAILED ({type(exc).__name__}: {str(exc)[:200]})")
        return False
    print(f"[CHECK] {name}: ok")
    return True


# ---------------------------------------------------------------- commands

def check(args) -> None:
    missing = [k for k, v in vars(settings()).items() if v in ("", None)]
    probes = {
        "Azure CLI and azd installed": lambda: require(shutil.which("az") and shutil.which("azd"), "install az and azd"),
        "Azure CLI login": lambda: subprocess.run([shutil.which("az"), "account", "show", "-o", "none"], check=True),
        "azd environment values": lambda: require(not missing, f"missing {missing}; run `azd up`"),
        "Table Storage data plane": ledger.list_runs,
        "AI Search": lambda: search.search("revenue", top=1, hybrid=False, semantic=False),
        "Microsoft-Decision-1.1": lambda: run(decide("check", "ok", {"q": {
            "type": "choice", "instructions": "Pick a.", "criteria": {"a": "a", "b": "b"}}})),
    }
    results = [_probe(name, fn) for name, fn in probes.items()]
    print("[CHECK] all prerequisites met" if all(results) else "[CHECK] some prerequisites failed")


def generate_docs(args) -> None:
    for path in documents.generate():
        print(f"[DOCS] {path}")


def ingest(args) -> None:
    for name in search.upload_documents():
        print(f"[INGEST] Uploaded {name} with trusted source metadata")
    search.create_pipeline()
    print("[INGEST] Index, data source, skillset, indexer and Foundry IQ knowledge base defined")
    result = search.run_indexer()
    print(f"[INGEST] Indexer {result['status']}: {result.get('itemsProcessed')} documents, "
          f"{result.get('itemsFailed')} failed")
    chunks = search.indexed_chunks()
    print(f"[INGEST] Metadata enrichment completed: {len(chunks)} chunks indexed")


def inspect_index(args) -> None:
    for c in search.indexed_chunks():
        print(f"{c['document_id']:<42} #{c['ordinal']:<2} {c['authority']:<17} {c['approval_status']:<9} "
              f"{c['content_category']:<19} {c.get('category_confidence') or 0:.2f}  "
              f"{c.get('business_entity') or '':<19} | {c['section']}")


def compare_retrieval(args) -> None:
    async def both():
        return {b: await search.retrieve(args.query, args.period, args.top, b) for b in ("foundry-iq", "search")}
    for backend, results in run(both()).items():
        print(f"[RETRIEVE] {backend}: {len(results)} passage(s)")
        for e in results:
            print(f"    {e.score:6.2f}  {e.location}  {' '.join(e.content.split())[:90]}")


def review(args) -> None:
    run(workflow.review(DRAFT_PATH, run_id=args.resume, concurrency=args.concurrency))


def runs(args) -> None:
    for r in ledger.list_runs():
        print(f"{r['RowKey']:<24} {r.get('status', ''):<10} claims={r.get('claim_count', '?'):<4} "
              f"{r.get('started_at', '')[:19]}  {(r.get('gate') or {}).get('execution_status', '')}")


def claims(args) -> None:
    for c in ledger.claims(args.run_id):
        print(f"{c['claim_id']:<15} {c['classification']:<24} {c.get('status', ''):<10} "
              f"{c.get('verdict') or '':<15} {c['original_statement'][:70]}")


def skill(args) -> None:
    cases = {c["id"]: c for c in evaluation.load(args.name)}
    case = cases.get(args.case) or next(iter(cases.values()))
    print(f"[SKILL] {args.name} {evaluation.version(args.name)} on golden case {case['id']}")
    show(run(evaluation.SKILLS[args.name][1](case)))


def evaluate(args) -> None:
    telemetry.setup()
    names = [*evaluation.SKILLS, "end-to-end", "mutation"] if args.name == "all" else [args.name]
    for name in names:
        if name == "end-to-end":
            result = run(evaluation.end_to_end())
        elif name == "mutation":
            result = run(evaluation.mutation_testing())
        else:
            result = run(evaluation.evaluate(name))
        print(f"[EVAL] {name}: {json.dumps(result['metrics'])}")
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
    command("ingest", ingest, "upload reference material, define the pipeline and run the indexer")
    command("inspect-index", inspect_index, "show enriched search documents")
    sub = command("compare-retrieval", compare_retrieval, "query both retrieval backends")
    sub.add_argument("query")
    sub.add_argument("--period", default=None)
    sub.add_argument("--top", type=int, default=5)
    for name, fn in (("review", review), ("demo", demo)):
        sub = command(name, fn, "start a disclosure review" if name == "review" else "run the complete demonstration")
        sub.add_argument("--resume", metavar="RUN_ID", default=None, help="resume an interrupted run")
        sub.add_argument("--concurrency", type=int, default=4)
    command("runs", runs, "list review runs")
    command("claims", claims, "show claim status for a run").add_argument("run_id")
    sub = command("skill", skill, "run one skill on a golden case")
    sub.add_argument("name", choices=list(evaluation.SKILLS))
    sub.add_argument("--case", default=None)
    command("eval", evaluate, "evaluate a skill, all skills, end-to-end or mutation testing").add_argument(
        "name", choices=[*evaluation.SKILLS, "all", "end-to-end", "mutation"])
    args = parser.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
