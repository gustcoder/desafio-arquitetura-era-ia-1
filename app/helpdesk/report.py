"""F3: relatório de temas, entregue como Asynchronous Request-Reply (ADR 0003)."""

import json
import threading
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException

from .ports import GatewayError, LLMGateway, TicketSource
from .schemas import PeriodInput, Topic, TopicsReport

CAPABILITY = "topics-report"
# O contexto do modelo (8.000 tokens) não comporta o mês inteiro: 150 tickets por chamada.
TICKETS_PER_CALL = 150
# Lotes em paralelo: o mês (34 lotes de ~10 s) cai de ~5,5 min para ~50 s.
PARALLEL_CALLS = 8
# Teto por lote: cobre a cadeia do gateway (até 3 destinos × 15 s). Um lote que estoura falha a
# tarefa, que assim chega a `failed` em menos de 60 s e nunca fica presa em `running`.
CALL_TIMEOUT_S = 55


def validate(period: PeriodInput) -> None:
    if period.start > period.end:
        raise HTTPException(status_code=422, detail="A data inicial é posterior à data final")


class ReportJobs:
    """Tarefas de relatório em memória: pending → running → done | failed."""

    def __init__(self, gateway: LLMGateway, tickets: TicketSource) -> None:
        self._gateway = gateway
        self._tickets = tickets
        self._jobs: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._runner = ThreadPoolExecutor(max_workers=2, thread_name_prefix="report-job")
        self._calls = ThreadPoolExecutor(max_workers=PARALLEL_CALLS, thread_name_prefix="report-call")

    def submit(self, period: PeriodInput) -> str:
        job_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._jobs[job_id] = {"state": "pending", "progress": None, "reason": None, "result": None}
        self._runner.submit(self._run, job_id, period)
        return job_id

    def get(self, job_id: str) -> dict | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return dict(job) if job else None

    def _update(self, job_id: str, **fields) -> None:
        with self._lock:
            self._jobs[job_id].update(fields)

    def _run(self, job_id: str, period: PeriodInput) -> None:
        try:
            selected = self._tickets.in_period(period.start, period.end)
            total = len(selected)
            self._update(job_id, state="running", progress=f"0/{total}")
            batches = [selected[i:i + TICKETS_PER_CALL] for i in range(0, total, TICKETS_PER_CALL)]
            futures = [self._calls.submit(self._topics_of, batch) for batch in batches]
            answers, done = [], 0
            try:
                for batch, future in zip(batches, futures):   # na ordem dos lotes
                    answers.append(future.result())
                    done += len(batch)
                    self._update(job_id, progress=f"{done}/{total}")
            except BaseException:
                for future in futures:
                    future.cancel()
                raise
            report = merge(period, total, answers)
            self._update(job_id, state="done", result=report)
        except GatewayError as error:
            self._update(job_id, state="failed", reason=str(error))
        except Exception as error:  # nunca deixar a tarefa presa em running
            traceback.print_exc()
            self._update(job_id, state="failed", reason=f"Erro inesperado: {type(error).__name__}")

    def _topics_of(self, batch: list[dict]) -> list[dict]:
        content = "\n".join(f"[{t['id']}] {t['text']}" for t in batch)
        return json.loads(self._gateway.complete(CAPABILITY, "topics", content, CALL_TIMEOUT_S))["topics"]


def merge(period: PeriodInput, total: int, answers: list[list[dict]]) -> TopicsReport:
    """Soma as respostas dos lotes, na ordem dos lotes (mesmo resultado da versão sequencial)."""
    totals: dict[str, dict] = {}
    for topics in answers:
        for item in topics:
            current = totals.setdefault(item["topic"], {"count": 0, "examples": []})
            current["count"] += item["count"]
            current["examples"] = (current["examples"] + item["examples"])[:3]
    items = [Topic(topic=name, **data) for name, data in totals.items()]
    items.sort(key=lambda t: (-t.count, t.topic))
    return TopicsReport(start=period.start, end=period.end, total_tickets=total, topics=items)
