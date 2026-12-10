"""Build the push stack from settings; pushes stay off when the key is missing."""

import asyncio
import logging
import time

from maxd.approvals.broker import ApprovalBroker
from maxd.notify.notifier import PushNotifier
from maxd.notify.sender import ApnsConfig, ApnsSender, http2_available
from maxd.notify.token import ProviderToken
from maxd.providers.secrets import SecretReadError, Secrets
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.goals import ScheduleStore

logger = logging.getLogger(__name__)

#: The Keychain item that holds the owner's .p8 key, and its environment override.
APNS_KEY_ACCOUNT = "apns-key"
APNS_KEY_ENV = "MAX_APNS_KEY"


async def build_notifier(
    settings: Settings,
    secrets: Secrets,
    devices: DeviceTokenStore,
    schedules: ScheduleStore,
    broker: ApprovalBroker,
) -> PushNotifier | None:
    """Attach pushes to the broker, or return None and say why.

    The key, the key id and the team id are all needed. A missing one turns
    pushes off for this process; it never fails a run or the startup.
    """
    if not settings.apns_configured:
        logger.info("push_disabled", extra={"reason": "missing_apns_settings"})
        return None
    if not http2_available():
        # Apple's push service speaks HTTP/2 only; without it nothing is sent.
        logger.info("push_disabled", extra={"reason": "missing_http2_package"})
        return None
    try:
        key = await secrets.get(APNS_KEY_ACCOUNT, APNS_KEY_ENV)
    except SecretReadError as error:
        logger.warning("push_disabled", extra={"reason": str(error)})
        return None
    if not key:
        logger.info("push_disabled", extra={"reason": "missing_apns_key"})
        return None
    config = ApnsConfig(
        key_id=settings.apns_key_id,
        team_id=settings.apns_team_id,
        topic=settings.apns_topic,
        production=settings.apns_environment == "production",
    )
    token = ProviderToken(config.key_id, config.team_id, key, time.monotonic)
    notifier = PushNotifier(ApnsSender(config, token, None, asyncio.sleep), devices, schedules)
    broker.notify = notifier
    logger.info("push_enabled", extra={"environment": settings.apns_environment})
    return notifier
