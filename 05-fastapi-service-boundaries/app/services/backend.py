import asyncio


TRANSACTIONS = {
    "TXN001": {"protocol": "AS2", "partner": "Partner_A", "status": "FAILED", "error_code": "MDN_TIMEOUT"},
    "TXN002": {"protocol": "SFTP", "partner": "Partner_B", "status": "SUCCESS", "error_code": None},
    "TXN003": {"protocol": "AS2", "partner": "Partner_C", "status": "FAILED", "error_code": "CONNECTION_ERROR"},
    "TXN004": {"protocol": "SFTP", "partner": "Partner_A", "status": "SUCCESS", "error_code": None},
    "TXN005": {"protocol": "AS2", "partner": "Partner_B", "status": "FAILED", "error_code": "SIGNATURE_ERROR"},
}


def backend_is_ready() -> bool:
    return isinstance(TRANSACTIONS, dict) and bool(TRANSACTIONS)


async def lookup_transaction(
    transaction_id: str, *, simulation_mode: str, simulation_delay_seconds: float
):
    if simulation_mode == "delay":
        await asyncio.sleep(simulation_delay_seconds)
    elif simulation_mode == "error":
        raise RuntimeError("Synthetic backend failure")
    return TRANSACTIONS.get(transaction_id)
