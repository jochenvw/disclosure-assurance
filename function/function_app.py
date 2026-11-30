"""Azure AI Search Custom Web API skill endpoint wrapping metadata_skill."""

import json
import logging

import azure.functions as func

from metadata_skill import enrich

app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)


@app.route(route="enrich", methods=["POST"])
def enrich_skill(req: func.HttpRequest) -> func.HttpResponse:
    results = []
    for record in req.get_json()["values"]:
        try:
            chunks = enrich(record["data"]["text"])
            results.append({"recordId": record["recordId"], "data": {"chunks": chunks}, "errors": [], "warnings": []})
        except Exception as exc:  # report per record, as the skill contract requires
            logging.exception("enrichment failed")
            results.append({"recordId": record["recordId"], "data": {}, "errors": [{"message": str(exc)}], "warnings": []})
    return func.HttpResponse(json.dumps({"values": results}), mimetype="application/json")
