"""Envio de mensagens. Nesta etapa só existe a simulação: nada sai do computador."""
import os
import uuid

BOTOES = ("Já paguei", "Preciso do boleto", "Falar com assessor")


def _enviar(telefone, texto, botoes=()):
    modo = os.getenv("MODO", "simulacao")
    if modo != "simulacao":
        raise RuntimeError(f"MODO={modo} ainda não existe; use MODO=simulacao")
    print(f"\n[SIMULAÇÃO] para final {telefone[-4:]}\n  {texto}")
    if botoes:
        print("  " + " ".join(f"[{b}]" for b in botoes))
    return f"sim-{uuid.uuid4()}"


def enviar_lembrete(telefone, texto):
    """Mensagem iniciada pela empresa (na Meta, exige template aprovado)."""
    return _enviar(telefone, texto, BOTOES)


def enviar_texto(telefone, texto):
    """Resposta livre (na Meta, só até 24h após a última mensagem do cliente)."""
    return _enviar(telefone, texto)
