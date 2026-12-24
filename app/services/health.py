import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping

from app.schemas.api import Health

Check = Callable[[], Awaitable[bool]]
logger = logging.getLogger(__name__)


async def check_health(
    checks: Mapping[str, Check], *, retrieval_enabled: bool
) -> Health:
    async def ready(name: str) -> bool:
        if name == "retrieval" and not retrieval_enabled:
            return False
        check = checks.get(name)
        if check is None:
            return False
        async with asyncio.timeout(3):
            return await check()

    names = Health.model_fields
    results = await asyncio.gather(
        *(ready(name) for name in names), return_exceptions=True
    )
    status = {}
    for name, result in zip(names, results, strict=True):
        if isinstance(result, BaseException):
            logger.warning("Не удалось проверить готовность %s", name)
        status[name] = result is True
    return Health.model_validate(status)
