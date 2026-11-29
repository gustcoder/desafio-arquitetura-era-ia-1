"""Ponto de composição: lê a configuração do ambiente, monta os adaptadores e expõe as rotas."""

import os

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse

from . import classification, extraction, report, suggestion
from .adapters.gateway import GatewayClient
from .adapters.tickets import JsonlTicketSource
from .ports import GatewayError
from .schemas import Classification, OrderData, PeriodInput, TicketInput, TopicsReport

gateway = GatewayClient(base_url=os.environ["GATEWAY_URL"], api_key=os.environ["GATEWAY_API_KEY"])
tickets = JsonlTicketSource(os.environ.get("TICKETS_FILE", "/data/tickets.jsonl"))
report_jobs = report.ReportJobs(gateway, tickets)

app = FastAPI(title="Helpdesk")


@app.exception_handler(GatewayError)
def gateway_unavailable(request: Request, error: GatewayError) -> JSONResponse:
    # Features síncronas: sem resposta dentro do teto, erro explícito (ADR 0004).
    return JSONResponse(status_code=503, content={"detail": str(error)})


@app.get("/health")
def health():
    return {"status": "ok"}


# ---------- F1: síncrono ----------
@app.post("/tickets/classification")
def classify_ticket(ticket: TicketInput) -> Classification:
    return classification.classify(ticket, gateway)


# ---------- F2: streaming (SSE) ----------
@app.post("/tickets/reply-suggestion")
def suggest_reply(ticket: TicketInput) -> StreamingResponse:
    return StreamingResponse(
        suggestion.events(ticket, gateway),
        media_type="text/event-stream",
        # X-Accel-Buffering: a borda (nginx) não acumula os trechos.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------- F4: síncrono ----------
@app.post("/tickets/extraction")
def extract_order_data(ticket: TicketInput) -> OrderData:
    return extraction.extract(ticket, gateway)


# ---------- F3: Asynchronous Request-Reply ----------
@app.post("/reports/topics", status_code=202)
def request_topics_report(period: PeriodInput) -> JSONResponse:
    report.validate(period)
    job_id = report_jobs.submit(period)
    status_url = f"/reports/topics/status/{job_id}"
    return JSONResponse(status_code=202, content={"id": job_id, "state": "pending", "status": status_url},
                        headers={"Location": status_url, "Retry-After": "5"})


@app.get("/reports/topics/status/{job_id}", response_model=None)
def topics_report_status(job_id: str) -> RedirectResponse | dict:
    job = report_jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Relatório não encontrado")
    if job["state"] == "done":
        return RedirectResponse(f"/reports/topics/{job_id}", status_code=303)
    body = {"state": job["state"], "progress": job["progress"]}
    if job["state"] == "failed":
        body["reason"] = job["reason"]
    return body


@app.get("/reports/topics/{job_id}")
def topics_report_result(job_id: str) -> TopicsReport:
    job = report_jobs.get(job_id)
    if job is None or job["state"] != "done":
        raise HTTPException(status_code=404, detail="Relatório não encontrado ou ainda não concluído")
    return job["result"]
