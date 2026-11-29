"""Suíte de caracterização (Feathers): fixa o comportamento observado da v1-coupled.

Tudo é exercitado pela borda (EDGE_URL, padrão http://localhost:8000), como o avaliador faz.
O provider simulado só é usado pelo endpoint /admin/reset, para garantir o modo normal.

As respostas esperadas ficam em golden/*.json. Para regravá-las (só faz sentido contra a
v1-coupled), rode com UPDATE_GOLDEN=1.
"""

import json
import os
from pathlib import Path

import httpx
import pytest

EDGE_URL = os.environ.get("EDGE_URL", "http://localhost:8000")
PROVIDER_URL = os.environ.get("PROVIDER_URL", "http://localhost:8090")
GOLDEN_DIR = Path(__file__).parent / "golden"
TICKETS_FILE = Path(__file__).resolve().parents[2] / "data" / "tickets.jsonl"
UPDATE = os.environ.get("UPDATE_GOLDEN") == "1"


@pytest.fixture(scope="session", autouse=True)
def provider_normal():
    httpx.post(f"{PROVIDER_URL}/admin/reset", timeout=10).raise_for_status()


@pytest.fixture(scope="session")
def client():
    with httpx.Client(base_url=EDGE_URL, timeout=60) as c:
        yield c


def load_tickets() -> dict[str, str]:
    with open(TICKETS_FILE, encoding="utf-8") as f:
        return {t["id"]: t["text"] for t in map(json.loads, f)}


TICKETS = load_tickets()


def golden(name: str, actual):
    """Compara `actual` com golden/<name>.json (ou grava, com UPDATE_GOLDEN=1)."""
    path = GOLDEN_DIR / f"{name}.json"
    if UPDATE:
        path.write_text(json.dumps(actual, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return
    expected = json.loads(path.read_text(encoding="utf-8"))
    assert actual == expected
