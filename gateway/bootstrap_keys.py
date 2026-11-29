"""Cria (ou atualiza) as chaves virtuais declaradas em keys.json. Idempotente.

Um valor "env:NOME" é lido da variável de ambiente NOME, para que a chave usada pela
aplicação venha do .env e não fique fixa no repositório.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:4000"
MASTER = os.environ["LITELLM_MASTER_KEY"]
KEYS_FILE = "/gateway/keys.json"
READY_FLAG = "/tmp/keys-ready"


def request(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"{BASE}{path}", data=data, method=method, headers={
        "Authorization": f"Bearer {MASTER}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def wait_ready(deadline_s: int = 300) -> None:
    start = time.monotonic()
    while time.monotonic() - start < deadline_s:
        try:
            if request("GET", "/health/readiness")[0] == 200:
                return
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            pass
        time.sleep(2)
    sys.exit("gateway não ficou pronto a tempo")


def resolve(value):
    if isinstance(value, str) and value.startswith("env:"):
        return os.environ[value[4:]]
    return value


def main() -> None:
    wait_ready()
    with open(KEYS_FILE, encoding="utf-8") as f:
        specs = json.load(f)["keys"]
    for spec in specs:
        spec = {k: resolve(v) for k, v in spec.items()}
        exists = request("GET", f"/key/info?key={spec['key']}")[0] == 200
        # Num reinício do gateway (mesmo banco), a chave já existe: reaplica a configuração.
        status, body = request("POST", "/key/update" if exists else "/key/generate", spec)
        if status != 200:
            sys.exit(f"falha ao provisionar a chave {spec.get('key_alias')}: {status} {body}")
        print(f"chave provisionada: {spec.get('key_alias')}", flush=True)
    open(READY_FLAG, "w").close()


if __name__ == "__main__":
    main()
