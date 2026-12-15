"""The base for response models whose schema names every field they send (task 530)."""

from pydantic import BaseModel, ConfigDict


class ResponseModel(BaseModel):
    """A model the engine sends: its published schema marks a field required
    whenever every answer carries it, default or not.

    Without this, ``engine/openapi.json`` marks a field required only when it
    has no default, so a field added with a default reads as optional and the
    contract gate calls it compatible for the new app with the old engine, even
    though the new app decodes it as required. A field the engine may omit
    (``exclude_if``) stays optional. Validation and request schemas are
    unaffected: the setting only changes the serialization-mode JSON schema.
    """

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


#: The ``info`` key and value that say this schema marks every always-sent
#: response field required. The contract gate reads it to tell a baseline
#: generated before task 530, whose defaulted fields read optional though the
#: engine sent them, from one generated after.
SENT_REQUIRED_KEY = "x-max-response-required"
SENT_REQUIRED_VALUE = "sent"
