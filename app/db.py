"""Banco de dados: conexão e criação das tabelas (SQLite)."""
import os
import sqlite3
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

TEXTO_PADRAO = (
    "Olá, {nome}! Aqui é da equipe de {assessor}, da GWM. "
    "Lembrete: a parcela do seu consórcio vence em {vencimento}. "
    "Para não receber mais lembretes, responda SAIR."
)

TABELAS = """
CREATE TABLE IF NOT EXISTS usuarios (
    id INTEGER PRIMARY KEY,
    nome TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    corretora TEXT NOT NULL DEFAULT 'GWM',
    perfil TEXT NOT NULL DEFAULT 'assessor'
);
CREATE TABLE IF NOT EXISTS modelos (
    id INTEGER PRIMARY KEY,
    texto TEXT NOT NULL,
    dono_id INTEGER REFERENCES usuarios(id),
    status TEXT NOT NULL DEFAULT 'pendente'
);
CREATE TABLE IF NOT EXISTS clientes (
    id INTEGER PRIMARY KEY,
    nome TEXT NOT NULL,
    telefone TEXT NOT NULL,
    telefone_chave TEXT NOT NULL UNIQUE,  -- ver importar.chave_telefone
    autorizado_em TEXT,                   -- vazio = não autorizou
    saiu_em TEXT,                         -- preenchido quando responde SAIR
    assessor_id INTEGER NOT NULL REFERENCES usuarios(id),
    modelo_id INTEGER NOT NULL DEFAULT 1 REFERENCES modelos(id)
);
CREATE TABLE IF NOT EXISTS parcelas (
    id INTEGER PRIMARY KEY,
    codigo TEXT NOT NULL UNIQUE,
    cliente_id INTEGER NOT NULL REFERENCES clientes(id),
    vencimento TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('aberta', 'paga')),
    na_planilha INTEGER NOT NULL DEFAULT 1,  -- 0 = sumiu da última planilha
    consultar_em TEXT                        -- cliente disse que pagou
);
CREATE TABLE IF NOT EXISTS envios (
    id INTEGER PRIMARY KEY,
    cliente_id INTEGER NOT NULL REFERENCES clientes(id),
    parcela_id INTEGER NOT NULL REFERENCES parcelas(id),
    data TEXT NOT NULL,
    status TEXT NOT NULL,                 -- enviando, enviado ou falhou
    mensagem_id TEXT,
    entrega TEXT,                         -- status informado pela Meta
    UNIQUE (cliente_id, data)             -- impede lembrete repetido no dia
);
-- Além das 5 tabelas do projeto:
CREATE TABLE IF NOT EXISTS avisos (
    id INTEGER PRIMARY KEY,
    assessor_id INTEGER NOT NULL REFERENCES usuarios(id),
    cliente_id INTEGER NOT NULL REFERENCES clientes(id),
    motivo TEXT NOT NULL,
    criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS mensagens_recebidas (
    id TEXT PRIMARY KEY                   -- a Meta pode reenviar a mesma mensagem
);
"""


def conectar():
    caminho = Path(os.getenv("DB_PATH", "dados/lembretes.db"))
    caminho.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(caminho)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(TABELAS)
    with con:
        # "aprovado" aqui vale só para a simulação.
        con.execute(
            "INSERT OR IGNORE INTO modelos (id, texto, status) VALUES (1, ?, 'aprovado')",
            (TEXTO_PADRAO,),
        )
    return con


def avisar_assessor(con, cliente, motivo):
    con.execute(
        "INSERT INTO avisos (assessor_id, cliente_id, motivo) VALUES (?, ?, ?)",
        (cliente["assessor_id"], cliente["id"], motivo),
    )
