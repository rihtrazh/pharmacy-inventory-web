import httpx

from app.core.config import settings
from app.marking.schemas import Acceptance


async def deliver(payload: Acceptance, *, retry: bool) -> None:
    url = f"{str(settings.mdlp_simulator_url).rstrip('/')}/701/{payload.attempt_key}"
    async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
        response = await client.get(url) if retry else None
        if response is None or response.status_code == 404:
            response = await client.put(url, json=payload.model_dump(mode="json"))
        response.raise_for_status()
        if Acceptance.model_validate(response.json()) != payload:
            raise ValueError("Имитатор вернул другой состав отправки.")
