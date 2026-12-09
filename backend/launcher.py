"""Inicia o servidor local e abre o navegador quando estiver pronto."""

import json
import threading
import webbrowser
from urllib.error import URLError
from urllib.request import urlopen

import uvicorn

URL = "http://127.0.0.1:8000/"


def already_running():
    try:
        with urlopen(f"{URL}openapi.json", timeout=2) as response:
            schema = json.load(response)
    except (URLError, OSError, ValueError):
        return False
    return {"/api/resumo", "/api/conciliacao", "/api/lotes"}.issubset(schema.get("paths", {}))


class LocalServer(uvicorn.Server):
    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        if self.started:
            print(f"Aplicação disponível em {URL}", flush=True)
            threading.Thread(target=webbrowser.open, args=(URL,), daemon=True).start()


if __name__ == "__main__":
    if already_running():
        print(f"A aplicação já está em execução em {URL}", flush=True)
        webbrowser.open(URL)
    else:
        LocalServer(uvicorn.Config("backend.main:app", host="127.0.0.1", port=8000)).run()
