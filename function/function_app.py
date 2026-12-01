"""Azure AI Search Custom Web API skill endpoint wrapping metadata_skill."""

import json
import logging
import os

import azure.functions as func

from metadata_skill import call_decision, enrich

app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)


def metered(context: dict):
    """call_decision plus one `model_usage` log line per call. Search indexers do not propagate trace
    context, so the line carries the document id and (draft pipeline) the review run id instead."""
    def call(body: dict) -> dict:
        payload = call_decision(body)
        usage = payload.get("usage") or {}
        logging.info("model_usage %s", json.dumps({
            **context, "stage": "ingestion", "skill": "metadata_classification",
            "model": os.environ["DECISION_DEPLOYMENT"],
            "input_tokens": usage.get("input_tokens", 0), "output_tokens": usage.get("output_tokens", 0)}))
        return payload
    return call


@app.route(route="enrich", methods=["POST"])
def enrich_skill(req: func.HttpRequest) -> func.HttpResponse:
    results = []
    for record in req.get_json()["values"]:
        data = record["data"]
        context = {"document_id": data.get("document_id"), "review_run_id": data.get("review_run_id")}
        try:
            chunks = enrich(data["text"], metered(context))
            results.append({"recordId": record["recordId"], "data": {"chunks": chunks}, "errors": [], "warnings": []})
        except Exception as exc:  # report per record, as the skill contract requires
            logging.exception("enrichment failed")
            results.append({"recordId": record["recordId"], "data": {}, "errors": [{"message": str(exc)}], "warnings": []})
    return func.HttpResponse(json.dumps({"values": results}), mimetype="application/json")