import pytest
from pydantic import ValidationError

from maxd.desktop.input import Step, chord, text_chunks


def test_chord_uses_mac_virtual_key_codes() -> None:
    assert chord("cmd+shift+a") == (0, (1 << 20) | (1 << 17))
    assert chord("return") == (36, 0)
    with pytest.raises(ValueError):
        chord("cmd+made-up")
    with pytest.raises(ValueError):
        chord("cmd+cmd+a")


def test_text_chunks_keep_supplementary_characters_intact() -> None:
    assert text_chunks("🙂a🙂", 3) == ((3, "🙂a"), (2, "🙂"))


@pytest.mark.parametrize(
    "arguments",
    [
        {"action": "click", "ref": "a01"},
        {"action": "scroll", "ref": "a1", "delta": 0},
        {"action": "type", "ref": "a1", "text": "typed", "app": "com.test.editor"},
        {"action": "press", "ref": "a1", "key": "cmd+unknown"},
        {"action": "click", "x": 20, "y": 30},
    ],
)
def test_steps_reject_ambiguous_or_unbound_input(arguments: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Step.model_validate(arguments)
