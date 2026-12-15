"""The owner's Safari, driven through AppleScript and ``do JavaScript`` (task 634).

Max's own browser is Chrome, on its own profile. Safari is the owner's:
their windows, their signed-in sites and their AutoFill. This package
drives one tab per run and never another session; a read is fenced and
marked untrusted like any page, and an action goes through the gate.
"""
