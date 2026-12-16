"""Build the push stack from settings; pushes stay off when the key is missing."""

import asyncio
import logging
import time

from maxd.approvals.broker import ApprovalBroker
from maxd.live.help import HelpBroker
from maxd.notify.live_activity_delivery import LiveActivityDelivery
from maxd.notify.live_activity_wiring import LiveActivityWiring
from maxd.notify.notifier import PushNotifier
from maxd.notify.presence import ClientPresence
from maxd.notify.sender import ApnsConfig, ApnsSender, http2_available
from maxd.notify.token import (
    ProviderToken,
    TokenKeyError,
    jwt_claims,
    jwt_header,
    read_key,
    sign_token,
)
from maxd.providers.secrets import SecretReadError, Secrets
from maxd.run_watchers import RunWatchers
from maxd.secret_requests.broker import SecretBroker
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, RunStore
from maxd.store.goals import ScheduleStore
from maxd.store.live_activity_tokens import LiveActivityTokenStore
from maxd.store.push_preferences import PushPreferenceStore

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
    watchers: RunWatchers,
    secret_broker: SecretBroker | None = None,
    help_broker: HelpBroker | None = None,
    presence: ClientPresence | None = None,
) -> PushNotifier | None:
    """Attach pushes to the broker, or return None and say why.

    The key, the key id and the team id are all needed. A missing or unusable
    one turns pushes off for this process; it never fails a run or the startup.
    """
    if not settings.apns_configured:
        logger.info("push_disabled", extra={"reason": "missing_apns_settings"})
        return None
    if not http2_available():
        # Apple's push service speaks HTTP/2 only; without it nothing is sent.
        logger.info("push_disabled", extra={"reason": "missing_http2_package"})
        return None
    try:
        text = await secrets.get(APNS_KEY_ACCOUNT, APNS_KEY_ENV)
    except SecretReadError as error:
        logger.warning("push_disabled", extra={"reason": str(error)})
        return None
    if not text:
        logger.info("push_disabled", extra={"reason": "missing_apns_key"})
        return None
    # The Keychain tool hands back a multi-line key hex-encoded; sign once here
    # so an unusable key turns pushes off now, not on the first phone alert.
    key = read_key(text)
    try:
        sign_token(
            jwt_header(settings.apns_key_id),
            jwt_claims(settings.apns_team_id, int(time.time())),
            key,
        )
    except TokenKeyError as error:
        logger.info("push_disabled", extra={"reason": type(error).__name__})
        return None
    config = ApnsConfig(
        key_id=settings.apns_key_id,
        team_id=settings.apns_team_id,
        topic=settings.apns_topic,
    )
    token = ProviderToken(config.key_id, config.team_id, key, time.time)
    sender = ApnsSender(config, token, None, asyncio.sleep)
    token_store = LiveActivityTokenStore(settings.database_path)
    wiring = LiveActivityWiring(
        LiveActivityDelivery(sender, token_store, lambda: int(time.time())),
        token_store,
        RunStore(settings.database_path),
        lambda: int(time.time()),
    )
    notifier = PushNotifier(
        sender,
        devices,
        schedules,
        broker.timeout_seconds,
        watchers,
        # The owner's switches (task 334): a push whose switch is off stays off.
        PushPreferenceStore(settings.database_path),
        live_activity=wiring,
        presence=presence,
    )
    broker.notify = notifier
    if secret_broker is not None:
        secret_broker.notify = notifier
    # Background, never awaited: a dead APNs must not delay serving.
    notifier.start_live_activity_sweep()
    if help_broker is not None:
        help_broker.notify = notifier
    logger.info("push_enabled")
    return notifier
