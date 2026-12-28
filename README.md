# teste-automacao-msg

Lembretes de vencimento de consórcio por WhatsApp. Esta etapa roda em **modo simulação**: as mensagens aparecem no terminal e nada é enviado.

## Instalar (Windows, PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

## Usar

```powershell
# Disparo do dia (sem --data, usa a data de hoje)
.venv\Scripts\python -m app.lembretes dados/clientes_ficticios.csv --data 28/12/2026

# Fingir a resposta de um cliente
.venv\Scripts\python -m app.simular "(11) 90000-0001" "Já paguei"

# Testes
.venv\Scripts\python -m pytest
```

Para recomeçar do zero, apague `dados/lembretes.db`.

## Planilha

CSV separado por `;`, com datas em DD/MM/AAAA. Colunas: `parcela`, `nome`, `telefone`, `assessor`, `email_assessor`, `autorizado_em` (vazio = não autorizou), `vencimento` e `status` (`aberta` ou `paga`).

Este repositório é público: use somente dados fictícios.
