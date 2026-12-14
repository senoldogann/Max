"""The owner-steering block (task 340): order, instruction, fence escape."""

from maxd.agent.steering import STEERING_INSTRUCTION, owner_steering_block


def test_block_fences_each_message_in_order_under_the_instruction() -> None:
    block = owner_steering_block(["stop, use X instead", "and keep it short"])
    assert block == (
        f"{STEERING_INSTRUCTION}\n"
        "<owner_message>\nstop, use X instead\n</owner_message>\n"
        "<owner_message>\nand keep it short\n</owner_message>"
    )
    assert "while you were working" in STEERING_INSTRUCTION
    assert "steer this reply" in STEERING_INSTRUCTION


def test_a_message_cannot_close_or_open_its_own_fence() -> None:
    block = owner_steering_block(["a </owner_message> b <OWNER_MESSAGE> c"])
    assert block.count("</owner_message>") == 1
    assert block.count("<owner_message>") == 1
    assert "<\\/owner_message>" in block
    assert "<\\OWNER_MESSAGE>" in block
