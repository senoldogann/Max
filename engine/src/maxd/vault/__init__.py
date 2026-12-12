"""Vault: the engine side of the password and card vault (docs/vault.md).

The secret values live only in the macOS Keychain, reached through the
signed helper (vault 2). This package holds the store rows and the
helper client; the tests' fake backend lives in ``tests/support``.
"""
