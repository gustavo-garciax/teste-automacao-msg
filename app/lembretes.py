"""Rotina diária: importa a planilha, revê pagamentos e dispara os lembretes.

Uso: python -m app.lembretes dados/clientes_ficticios.csv --data 28/12/2026
"""
import argparse
import os
import sys
from contextlib import closing
from datetime import date, datetime

from app import whatsapp
from app.db import avisar_assessor, conectar
from app.importar import ErroImportacao, importar


def quem_recebe(con, hoje):
    """Vence hoje, está aberta, autorizou, não saiu e ainda não recebeu hoje."""
    return con.execute(
        """SELECT c.id, c.nome, c.telefone, u.nome AS assessor, m.texto,
                  MIN(p.id) AS parcela_id, p.vencimento
           FROM parcelas p
           JOIN clientes c ON c.id = p.cliente_id
           JOIN usuarios u ON u.id = c.assessor_id
           JOIN modelos m ON m.id = c.modelo_id AND m.status = 'aprovado'
           LEFT JOIN envios e ON e.cliente_id = c.id AND e.data = p.vencimento
           WHERE p.vencimento = ? AND p.status = 'aberta' AND p.na_planilha = 1
             AND c.autorizado_em IS NOT NULL AND c.autorizado_em <= ?
             AND c.saiu_em IS NULL
             AND (e.id IS NULL OR e.status = 'falhou')
           GROUP BY c.id ORDER BY c.id""",
        (hoje.isoformat(), hoje.isoformat()),
    ).fetchall()


def montar_texto(cliente):
    vencimento = date.fromisoformat(cliente["vencimento"]).strftime("%d/%m/%Y")
    return (
        cliente["texto"]
        .replace("{nome}", cliente["nome"].split()[0])
        .replace("{assessor}", cliente["assessor"])
        .replace("{vencimento}", vencimento)
    )


def disparar(con, hoje):
    dia = hoje.isoformat()
    usados = con.execute(
        "SELECT COUNT(*) FROM envios WHERE data = ? AND status != 'falhou'", (dia,)
    ).fetchone()[0]
    vagas = max(0, int(os.getenv("LIMITE_DIARIO", "250")) - usados)
    fila = quem_recebe(con, hoje)
    resultado = {"enviados": 0, "falhas": 0, "fora_do_limite": max(0, len(fila) - vagas)}

    for cliente in fila[:vagas]:
        # Reserva antes de enviar. Se o programa cair no meio, não repete o envio.
        with con:
            reservado = con.execute(
                """INSERT INTO envios (cliente_id, parcela_id, data, status)
                   VALUES (?, ?, ?, 'enviando')
                   ON CONFLICT (cliente_id, data) DO UPDATE SET status = 'enviando'
                   WHERE envios.status = 'falhou'""",
                (cliente["id"], cliente["parcela_id"], dia),
            ).rowcount
        if not reservado:
            continue
        try:
            mensagem_id, status = whatsapp.enviar_lembrete(cliente["telefone"], montar_texto(cliente)), "enviado"
            resultado["enviados"] += 1
        except Exception as erro:
            print(f"Falha no envio para o cliente {cliente['id']}: {erro}", file=sys.stderr)
            mensagem_id, status = None, "falhou"
            resultado["falhas"] += 1
        with con:
            con.execute(
                "UPDATE envios SET status = ?, mensagem_id = ? WHERE cliente_id = ? AND data = ?",
                (status, mensagem_id, cliente["id"], dia),
            )
    return resultado


def rever_pagamentos(con, hoje):
    """Quem disse "já paguei" e continua em aberto vira aviso para o assessor."""
    pendentes = con.execute(
        """SELECT p.id AS parcela_id, p.codigo, p.status, c.id, c.assessor_id
           FROM parcelas p JOIN clientes c ON c.id = p.cliente_id
           WHERE p.consultar_em <= ?""",
        (hoje.isoformat(),),
    ).fetchall()
    avisos = 0
    with con:
        for item in pendentes:
            if item["status"] == "aberta":
                avisar_assessor(con, item, f"Disse que pagou, mas a parcela {item['codigo']} continua aberta")
                avisos += 1
            con.execute("UPDATE parcelas SET consultar_em = NULL WHERE id = ?", (item["parcela_id"],))
    return avisos


def rotina_diaria(con, planilha, hoje):
    importar(con, planilha)  # se falhar, a exceção impede o disparo
    avisos = rever_pagamentos(con, hoje)
    return {**disparar(con, hoje), "avisos_de_pagamento": avisos}


def main():
    parser = argparse.ArgumentParser(description="Disparo diário de lembretes")
    parser.add_argument("planilha")
    parser.add_argument("--data", help="DD/MM/AAAA; o padrão é hoje",
                        type=lambda t: datetime.strptime(t, "%d/%m/%Y").date(), default=date.today())
    args = parser.parse_args()
    with closing(conectar()) as con:
        try:
            resultado = rotina_diaria(con, args.planilha, args.data)
        except ErroImportacao as erro:
            sys.exit(f"NADA FOI ENVIADO. Erro na planilha: {erro}")
    print("\nResumo:", ", ".join(f"{k}={v}" for k, v in resultado.items()))
    if resultado["falhas"] or resultado["fora_do_limite"]:
        sys.exit("ATENÇÃO: nem todos os clientes receberam.")


if __name__ == "__main__":
    main()
