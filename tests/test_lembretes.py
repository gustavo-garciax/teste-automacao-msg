from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import whatsapp
from app.db import conectar
from app.importar import ErroImportacao
from app.lembretes import disparar, rotina_diaria
from app.main import app
from app.simular import responder

HOJE = date(2026, 12, 28)
PLANILHA = Path(__file__).parent.parent / "dados" / "clientes_ficticios.csv"
ANA = "(11) 90000-0001"


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "teste.db"))
    monkeypatch.setenv("MODO", "simulacao")
    monkeypatch.setenv("LIMITE_DIARIO", "250")
    monkeypatch.setenv("META_APP_SECRET", "segredo")
    monkeypatch.setenv("META_VERIFY_TOKEN", "token")
    con = conectar()
    yield con
    con.close()


@pytest.fixture
def planilha(tmp_path):
    def criar(trocar="", por=""):
        arquivo = tmp_path / "p.csv"
        arquivo.write_text(PLANILHA.read_text("utf-8").replace(trocar, por) if trocar
                           else PLANILHA.read_text("utf-8"), "utf-8")
        return arquivo
    return criar


def motivos(con):
    return [a["motivo"] for a in con.execute("SELECT motivo FROM avisos ORDER BY id")]


def test_so_recebe_quem_deve(con):
    assert rotina_diaria(con, PLANILHA, HOJE)["enviados"] == 2
    nomes = [r[0] for r in con.execute("SELECT c.nome FROM envios e JOIN clientes c ON c.id = e.cliente_id")]
    assert nomes == ["Ana Teste", "Davi Teste"]


def test_nao_repete_no_mesmo_dia(con):
    rotina_diaria(con, PLANILHA, HOJE)
    assert rotina_diaria(con, PLANILHA, HOJE)["enviados"] == 0


def test_duas_parcelas_no_dia_geram_um_lembrete(con, planilha):
    extra = "P006;Ana Teste;11900000001;Carla Exemplo;carla@example.com;01/12/2026;28/12/2026;aberta\nP001;"
    assert rotina_diaria(con, planilha("P001;", extra), HOJE)["enviados"] == 2


@pytest.mark.parametrize("trocar,por", [("90000-0004", "123"), ("29/12/2026", "2026-12-29"), ("vencimento", "data")])
def test_planilha_com_erro_nao_envia_nem_grava(con, planilha, trocar, por):
    with pytest.raises(ErroImportacao):
        rotina_diaria(con, planilha(trocar, por), HOJE)
    assert con.execute("SELECT COUNT(*) FROM envios").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM clientes").fetchone()[0] == 0


def test_limite_diario(con, monkeypatch):
    monkeypatch.setenv("LIMITE_DIARIO", "1")
    r = rotina_diaria(con, PLANILHA, HOJE)
    assert (r["enviados"], r["fora_do_limite"]) == (1, 1)
    assert disparar(con, HOJE)["enviados"] == 0


def test_falha_pode_ser_reenviada(con, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(whatsapp, "enviar_lembrete", lambda *a: 1 / 0)
        assert rotina_diaria(con, PLANILHA, HOJE)["falhas"] == 2
    assert disparar(con, HOJE)["enviados"] == 2


def test_sair_vale_mesmo_apos_nova_importacao(con):
    rotina_diaria(con, PLANILHA, HOJE - timedelta(days=1))
    assert responder(ANA, "sair.").status_code == 200
    assert rotina_diaria(con, PLANILHA, HOJE)["enviados"] == 1


def test_reconhece_numero_sem_nono_digito(con):
    rotina_diaria(con, PLANILHA, HOJE)
    responder("55 11 0000-0001", "SAIR")
    assert con.execute("SELECT saiu_em FROM clientes WHERE nome = 'Ana Teste'").fetchone()[0]


def test_ja_paguei_e_continua_aberta_avisa_assessor(con):
    rotina_diaria(con, PLANILHA, HOJE)
    responder(ANA, "Já paguei")
    assert motivos(con) == []
    rotina_diaria(con, PLANILHA, max(HOJE, date.today()) + timedelta(days=2))
    assert motivos(con) == ["Disse que pagou, mas a parcela P001 continua aberta"]


def test_ja_paguei_com_baixa_confirma(con, planilha, capsys):
    rotina_diaria(con, PLANILHA, HOJE)
    paga = planilha("01/12/2026;28/12/2026;aberta", "01/12/2026;28/12/2026;paga")
    rotina_diaria(con, paga, HOJE)
    responder(ANA, "Já paguei")
    assert "pagamento está confirmado" in capsys.readouterr().out


def test_boleto_assessor_e_texto_livre(con):
    rotina_diaria(con, PLANILHA, HOJE)
    for texto in ("Preciso do boleto", "Falar com assessor", "posso pagar amanhã?"):
        responder(ANA, texto)
    assert motivos(con) == ["Pediu o boleto", "Quer falar com o assessor", "Escreveu: posso pagar amanhã?"]


def test_mensagem_reenviada_pela_meta_conta_uma_vez(con):
    rotina_diaria(con, PLANILHA, HOJE)
    responder(ANA, "Preciso do boleto", "m1")
    responder(ANA, "Preciso do boleto", "m1")
    assert len(motivos(con)) == 1


def test_webhook_recusa_quem_nao_e_a_meta(con, monkeypatch):
    web = TestClient(app)
    assert web.post("/webhook", json={}, headers={"X-Hub-Signature-256": "sha256=falsa"}).status_code == 403
    assert web.post("/webhook", json={}).status_code == 403
    url = "/webhook?hub.mode=subscribe&hub.challenge=42&hub.verify_token="
    assert web.get(url + "token").text == "42"
    assert web.get(url + "errado").status_code == 403
    monkeypatch.setenv("META_APP_SECRET", "")
    assert responder(ANA, "SAIR").status_code == 403


def test_modo_real_ainda_bloqueado(monkeypatch):
    monkeypatch.setenv("MODO", "real")
    with pytest.raises(RuntimeError):
        whatsapp.enviar_texto("5511900000001", "oi")
