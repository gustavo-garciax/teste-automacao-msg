"""Lê a planilha (CSV separado por ;) e grava no banco.

É tudo ou nada: se uma linha tiver erro, nenhuma é gravada.
"""
import csv
import io
import re
from datetime import datetime
from pathlib import Path

COLUNAS = {
    "parcela", "nome", "telefone", "assessor", "email_assessor",
    "autorizado_em", "vencimento", "status",
}


class ErroImportacao(Exception):
    pass


def normalizar_telefone(texto):
    """(11) 90000-0001 -> 5511900000001"""
    numeros = re.sub(r"\D", "", texto)
    if len(numeros) in (10, 11):
        numeros = "55" + numeros
    if len(numeros) not in (12, 13) or not numeros.startswith("55"):
        raise ValueError("telefone inválido")
    return numeros


def chave_telefone(telefone):
    """Tira o nono dígito: o WhatsApp às vezes informa o número sem ele."""
    if len(telefone) == 13 and telefone.startswith("55") and telefone[4] == "9":
        return telefone[:4] + telefone[5:]
    return telefone


def _data(texto):
    return datetime.strptime(texto, "%d/%m/%Y").date().isoformat()


def ler_planilha(caminho):
    try:
        conteudo = Path(caminho).read_bytes()
    except OSError as erro:
        raise ErroImportacao(f"não consegui abrir a planilha: {erro}") from erro
    try:
        texto = conteudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = conteudo.decode("cp1252", errors="replace")  # CSV comum do Excel

    leitor = csv.DictReader(io.StringIO(texto), delimiter=";")
    faltando = COLUNAS - set(leitor.fieldnames or [])
    if faltando:
        raise ErroImportacao(f"faltam colunas: {', '.join(sorted(faltando))}")

    linhas, erros, codigos, clientes = [], [], set(), {}
    for numero, bruta in enumerate(leitor, start=2):
        linha = {c: (bruta[c] or "").strip() for c in COLUNAS}
        try:
            for campo in ("parcela", "nome", "assessor", "email_assessor"):
                if not linha[campo]:
                    raise ValueError(f"{campo} vazio")
            linha["telefone"] = normalizar_telefone(linha["telefone"])
            linha["email_assessor"] = linha["email_assessor"].lower()
            linha["vencimento"] = _data(linha["vencimento"])
            linha["autorizado_em"] = _data(linha["autorizado_em"]) if linha["autorizado_em"] else None
            linha["status"] = linha["status"].lower()
            if linha["status"] not in ("aberta", "paga"):
                raise ValueError("status deve ser aberta ou paga")
            if linha["parcela"] in codigos:
                raise ValueError("parcela repetida")
            codigos.add(linha["parcela"])
            # O mesmo telefone não pode ter dados diferentes entre as linhas.
            dados = (linha["nome"], linha["email_assessor"], linha["autorizado_em"])
            if clientes.setdefault(chave_telefone(linha["telefone"]), dados) != dados:
                raise ValueError("mesmo telefone com nome, assessor ou autorização diferentes")
            linhas.append(linha)
        except ValueError as erro:
            erros.append(f"linha {numero}: {erro}")
    if erros:
        raise ErroImportacao("; ".join(erros))
    if not linhas:
        raise ErroImportacao("planilha sem clientes")
    return linhas


def importar(con, caminho):
    linhas = ler_planilha(caminho)
    with con:  # transação: grava tudo ou nada
        con.execute("UPDATE parcelas SET na_planilha = 0")
        for linha in linhas:
            assessor_id = con.execute(
                """INSERT INTO usuarios (nome, email) VALUES (?, ?)
                   ON CONFLICT (email) DO UPDATE SET nome = excluded.nome
                   RETURNING id""",
                (linha["assessor"], linha["email_assessor"]),
            ).fetchone()["id"]
            # saiu_em fica de fora: a planilha não desfaz um SAIR.
            cliente_id = con.execute(
                """INSERT INTO clientes (nome, telefone, telefone_chave, autorizado_em, assessor_id)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT (telefone_chave) DO UPDATE SET
                       nome = excluded.nome, telefone = excluded.telefone,
                       autorizado_em = excluded.autorizado_em,
                       assessor_id = excluded.assessor_id
                   RETURNING id""",
                (linha["nome"], linha["telefone"], chave_telefone(linha["telefone"]),
                 linha["autorizado_em"], assessor_id),
            ).fetchone()["id"]
            con.execute(
                """INSERT INTO parcelas (codigo, cliente_id, vencimento, status)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT (codigo) DO UPDATE SET
                       cliente_id = excluded.cliente_id, vencimento = excluded.vencimento,
                       status = excluded.status, na_planilha = 1""",
                (linha["parcela"], cliente_id, linha["vencimento"], linha["status"]),
            )
    return len(linhas)
