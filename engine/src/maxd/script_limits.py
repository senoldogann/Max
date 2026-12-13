"""Limits shared by ``apple_script`` and its approval card (task 324).

The owner approves a script on a card that shows every character, so the
tool refuses a longer script before the gate and the stored card never
cuts one. Both sides read the limit here.
"""

#: The longest script accepted, and the longest script row a card keeps.
SCRIPT_ROW_LIMIT = 4_000
