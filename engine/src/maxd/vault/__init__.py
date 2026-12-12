"""Vault: the engine side of the password and card vault (docs/vault.md).

The secret values live only in the macOS Keychain, reached through the
signed helper (vault 2). This package holds the store rows, the helper
client and the tests' fake backend; the helper binary itself is built
by the Mac app.
"""
