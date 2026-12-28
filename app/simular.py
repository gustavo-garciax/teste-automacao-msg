"""Finge ser um cliente respondendo, sem Meta e sem internet.

Uso: python -m app.simular "(11) 90000-0001" "Já paguei"
"""
import hashlib
import hmac
import json
import os
import sys
import uuid
from contextlib import closing

from fastapi.testclient import TestClient

from app.db import conectar
from app.importar import normalizar_telefone
from app.main import app
from app.whatsapp import BOTOES


def responder(telefone, texto, mensagem_id=None):
    mensagem = {"id": mensagem_id or f"sim-{uuid.uuid4()}", "from": normalizar_telefone(telefone)}
    if texto in BOTOES:
        mensagem |= {"type": "button", "button": {"text": texto, "payload": texto}}
    else:
        mensagem |= {"type": "text", "text": {"body": texto}}
    corpo = json.dumps({"entry": [{"changes": [{"value": {"messages": [mensagem]}}]}]}).encode()
    segredo = os.getenv("META_APP_SECRET", "").encode()
    assinatura = "sha256=" + hmac.new(segredo, corpo, hashlib.sha256).hexdigest()
    return TestClient(app).post("/webhook", content=corpo, headers={"X-Hub-Signature-256": assinatura})


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    resposta = responder(sys.argv[1], sys.argv[2])
    if resposta.status_code != 200:
        sys.exit(f"Webhook recusou ({resposta.status_code}). Confira META_APP_SECRET no .env.")
    with closing(conectar()) as con:
        print("\nAvisos gravados para os assessores:")
        for a in con.execute("""SELECT u.nome AS assessor, c.nome AS cliente, a.motivo FROM avisos a
                                JOIN usuarios u ON u.id = a.assessor_id
                                JOIN clientes c ON c.id = a.cliente_id ORDER BY a.id"""):
            print(f"  {a['assessor']} <- {a['cliente']}: {a['motivo']}")
