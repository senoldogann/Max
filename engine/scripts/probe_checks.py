"""The probe pairings' pure expectations.

What one verdict and one raw answer must say for a pairing, derived
from the two API versions the workflow read from the contract
machinery, never from the verdict, so a planted wrong side in
either message turns the job red. Standard library only.
"""

type Json = bool | int | float | str | list[Json] | dict[str, Json] | None
type JsonObject = dict[str, Json]

EXPECTED_STEPS = ["version", "list", "open", "send", "stream", "approval", "policy"]
# The words that name each side, in the app's update-needed sentence
# (MaxKit's updateNeededMessage) and in the engine's 426 sentence.
APP_SENTENCE = "Update this app"
MAC_SENTENCE = "Update Max on the Mac"
ENGINE_APP_SENTENCE = "This app is too old"
ENGINE_MAC_SENTENCE = "Max on your Mac is older"


def expected_side(app_api: int, engine_api: int) -> str | None:
    """The side a pairing asks to update, or None when versions agree.

    A newer engine than the app means the app updates; a newer app
    than the engine means Max on the Mac updates.
    """
    if engine_api > app_api:
        return "app"
    if app_api > engine_api:
        return "mac"
    return None


def _text(verdict: JsonObject, key: str) -> str | None:
    value = verdict.get(key)
    return value if isinstance(value, str) else None


def _integer(verdict: JsonObject, key: str) -> int | None:
    value = verdict.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def check_verdict(verdict: JsonObject, app_api: int, engine_api: int) -> list[str]:
    """Every way one probe verdict breaks its pairing's expectation."""
    errors: list[str] = []
    if _integer(verdict, "app_api") != app_api:
        errors.append(f"probe reports app_api {verdict.get('app_api')!r}, expected {app_api}")
    if _integer(verdict, "engine_api") != engine_api:
        errors.append(
            f"probe reports engine_api {verdict.get('engine_api')!r}, expected {engine_api}"
        )
    side = expected_side(app_api, engine_api)
    if side is None:
        if verdict.get("verdict") != "ok":
            errors.append(
                f"same API version but verdict is {verdict.get('verdict')!r} "
                f"at step {verdict.get('step')!r}: {verdict.get('error')!r}"
            )
            return errors
        if verdict.get("steps") != EXPECTED_STEPS:
            errors.append(f"steps are {verdict.get('steps')!r}, expected {EXPECTED_STEPS!r}")
        if not _text(verdict, "reply"):
            errors.append("the streamed reply is empty")
        if verdict.get("approval") != "allowed":
            errors.append(f"approval is {verdict.get('approval')!r}, expected 'allowed'")
        categories = _integer(verdict, "policy_categories")
        if categories is None or categories < 1:
            errors.append(f"policy_categories is {verdict.get('policy_categories')!r}")
        return errors
    if verdict.get("verdict") != "update-needed":
        errors.append(
            f"API {app_api} app against API {engine_api} engine but verdict is "
            f"{verdict.get('verdict')!r}, expected 'update-needed', "
            f"at step {verdict.get('step')!r}: {verdict.get('error')!r}"
        )
        return errors
    if verdict.get("side") != side:
        errors.append(f"verdict names side {verdict.get('side')!r}, expected {side!r}")
    message = _text(verdict, "message") or ""
    wanted, unwanted = (
        (APP_SENTENCE, MAC_SENTENCE) if side == "app" else (MAC_SENTENCE, APP_SENTENCE)
    )
    if wanted not in message or unwanted in message:
        errors.append(f"app sentence {message!r} does not name the {side} side")
    return errors


def check_raw(status: int, body: Json, app_api: int, engine_api: int) -> list[str]:
    """Every way the raw answer to the app's API version breaks expectation.

    The probe reads the app's behaviour; this reads the engine's own
    426, which the app never shows verbatim.
    """
    side = expected_side(app_api, engine_api)
    if side is None:
        if status != 200:
            return [f"same API version but the raw request answered {status}"]
        return []
    errors: list[str] = []
    if status != 426:
        return [f"API {app_api} request against API {engine_api} engine answered {status}, not 426"]
    detail = body.get("detail") if isinstance(body, dict) else None
    if not isinstance(detail, dict):
        return [f"the 426 body carries no detail object: {body!r}"]
    if detail.get("code") != "api_version_mismatch":
        errors.append(f"the 426 code is {detail.get('code')!r}, not 'api_version_mismatch'")
    if detail.get("api_version") != engine_api:
        errors.append(
            f"the 426 api_version is {detail.get('api_version')!r}, expected {engine_api}"
        )
    sentence = detail.get("error")
    sentence = sentence if isinstance(sentence, str) else ""
    wanted, unwanted = (
        (ENGINE_APP_SENTENCE, ENGINE_MAC_SENTENCE)
        if side == "app"
        else (ENGINE_MAC_SENTENCE, ENGINE_APP_SENTENCE)
    )
    if wanted not in sentence or unwanted in sentence:
        errors.append(f"engine sentence {sentence!r} does not name the {side} side")
    return errors
