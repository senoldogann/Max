# Vault helper wire-format tests

Task 309 starts with a dormant, Foundation-only v1 parser and failure
replies. These files are not part of any app or helper target. They do
not access a Keychain, browser profile, persistent store or production
engine. All unauthenticated requests are refused, including valid ones.

The [v1 protocol](../../engine/src/maxd/vault/protocol.py) sends one
newline-terminated JSON object. The parser checks frame size, shape,
version and exact fields. It rejects trailing commas in both the request
and the opaque JSON object, including nested objects and arrays. The
account prefix and suffix check format only, not an item's origin or
caller authorization.
The parser receives bounded fixture data; any future transport must
also enforce the input limit before buffering a request.

Run the fixture checks with Swift 6.2 from the repository root:

```sh
cat apps/vault-helper/VaultWire.swift apps/vault-helper/tests/VaultWireChecks.swift \
  | swiftc -frontend -interpret -
```

These checks use synthetic data only. Keep the helper unbundled until
the trusted caller and authorization boundary is implemented and
verified. Signing or embedding an executable does not authenticate
the process that invokes it.
