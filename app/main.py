"""Webhook: recebe da Meta as respostas dos clientes.

Uso: uvicorn app.main:app --reload
"""
import hashlib
import hmac
import json
import logging
import os
from contextlib import closing
from datetime import date, timedelta

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse

from app import whatsapp
from app.db import avisar_assessor, conectar
from app.importar import chave_telefone

app = FastAPI(title="Lembretes de consórcio")
log = logging.getLogger(__name__)


@app.get("/webhook")
def verificar(request: Request):
    """A Meta chama uma vez, ao cadastrar o endereço."""
    q = request.query_params
    esperado = os.getenv("META_VERIFY_TOKEN", "")
    recebido = q.get("hub.verify_token", "")
    if (esperado and q.get("hub.mode") == "subscribe"
            and hmac.compare_digest(recebido.encode(), esperado.encode())):
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise HTTPException(403)


def assinatura_valida(corpo, assinatura):
    """Só quem tem o segredo do app (a Meta) consegue gerar esta assinatura."""
    segredo = os.getenv("META_APP_SECRET", "")
    if not segredo:
        return False
    esperada = "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperada.encode(), assinatura.encode())


@app.post("/webhook")
async def receber(request: Request):
    corpo = await request.body()
    if not assinatura_valida(corpo, request.headers.get("X-Hub-Signature-256", "")):
        raise HTTPException(403)
    with closing(conectar()) as con:
        for entrada in json.loads(corpo).get("entry", []):
            for mudanca in entrada.get("changes", []):
                valor = mudanca.get("value", {})
                for status in valor.get("statuses", []):
                    with con:
                        con.execute("UPDATE envios SET entrega = ? WHERE mensagem_id = ?",
                                    (status["status"], status["id"]))
                for mensagem in valor.get("messages", []):
                    tratar_mensagem(con, mensagem)
    return {"ok": True}


def tratar_mensagem(con, mensagem):
    with con:
        nova = con.execute("INSERT OR IGNORE INTO mensagens_recebidas VALUES (?)",
                           (mensagem["id"],)).rowcount
        if not nova:
            return
        cliente = con.execute("SELECT * FROM clientes WHERE telefone_chave = ?",
                              (chave_telefone(mensagem["from"]),)).fetchone()
        if cliente is None:
            log.warning("Mensagem de número que não está na base; ignorada")
            return
        resposta = decidir_resposta(con, cliente, mensagem)
    whatsapp.enviar_texto(cliente["telefone"], resposta)


def decidir_resposta(con, cliente, mensagem):
    tipo = mensagem.get("type")
    texto = mensagem.get(tipo, {}).get("text" if tipo == "button" else "body", "") if tipo in ("button", "text") else ""
    comando = texto.strip(" .!\"'\n").casefold()

    if comando == "sair":
        con.execute("UPDATE clientes SET saiu_em = CURRENT_TIMESTAMP WHERE id = ?", (cliente["id"],))
        return "Pronto, você não vai mais receber nossos lembretes."
    if comando == "já paguei":
        return conferir_pagamento(con, cliente, mensagem)
    if comando == "preciso do boleto":
        avisar_assessor(con, cliente, "Pediu o boleto")
        return "Avisamos seu assessor, que vai enviar o boleto."
    if comando == "falar com assessor":
        avisar_assessor(con, cliente, "Quer falar com o assessor")
    else:
        avisar_assessor(con, cliente, f"Escreveu: {texto}" if texto else f"Enviou uma mensagem do tipo {tipo}")
    return "Recebemos sua mensagem. Seu assessor vai falar com você."


def conferir_pagamento(con, cliente, mensagem):
    # Usa o lembrete em que o cliente clicou; se não achar, o mais recente.
    envio = con.execute(
        "SELECT data FROM envios WHERE cliente_id = ? ORDER BY mensagem_id IS ? DESC, data DESC LIMIT 1",
        (cliente["id"], mensagem.get("context", {}).get("id", "")),
    ).fetchone()
    if envio is None:
        avisar_assessor(con, cliente, "Disse que pagou, mas não há lembrete enviado")
        return "Recebemos sua mensagem. Seu assessor vai falar com você."
    abertas = con.execute(
        "UPDATE parcelas SET consultar_em = ? WHERE cliente_id = ? AND vencimento = ? AND status = 'aberta'",
        ((date.today() + timedelta(days=1)).isoformat(), cliente["id"], envio["data"]),
    ).rowcount
    if abertas:
        return "Obrigado! O pagamento ainda não apareceu aqui. Vamos conferir de novo."
    return "Obrigado! Seu pagamento está confirmado."
