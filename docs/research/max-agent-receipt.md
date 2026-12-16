# Proposed release receipt for MaxAgent (task 254)

This is a test vector, **not** an installer change or permission to launch. Nothing in
Max.app, MaxAgent or maxd reads it. It establishes a byte-level contract that a future
native verifier can check independently, without a signing identity or a live install.
The packaged engine still follows the [existing install contract](../architecture/apps/engine-install.md).

## Offline interoperability test

From `engine/`, with its locked test environment:

```sh
uv run --frozen python -I -m unittest discover -s ../apps/scripts/tests -p test_max_agent_receipt.py
```

`apps/scripts/tests/max_agent_receipt_vectors.txt` has two ASCII fixture rows:
architecture label, hex payload, hex detached signature. The label is for tests only.
The synthetic public point is in the test, not the receipt. No signing key is stored.
The signatures cover exactly 116 binary bytes. All unsigned integers are big-endian.

| Offset | Bytes | Field |
| ---: | ---: | --- |
| 0 | 16 | ASCII `MaxAgent.release`, no terminator; macOS release only |
| 16 | 1 | Format 1 |
| 17 | 1 | Algorithm 1: P-256 ECDSA with SHA-256, X9.62 DER signature |
| 18 | 1 | Selected native slice: 1 arm64, 2 x86_64 |
| 19 | 1 | Reserved, zero |
| 20 | 4 | Positive signing key generation |
| 24 | 8 | Positive release number, distinct from marketing version |
| 32 | 32 | Raw bundled engine build-id digest |
| 64 | 20 | Native entry's selected CodeDirectory hash (SHA-256 truncated to 20 bytes) |
| 84 | 32 | SHA-256 of a sealed runtime artifact |

Use an independently trusted release descriptor to construct exactly these bytes;
do not infer the expected target, key or release floor from the supplied receipt.
The public point is 65-byte uncompressed X9.63. Verify the signed **message**, not a
second hash of its digest. Identify a release by the signed fields, not by signature bytes.
A vector's hashes are stand-ins, not measurements of any executable or operating system.

## Gates before any release integration

- Release signing must bind the pin, allowed builds, slice identities and any permitted
  rollback to an independently protected artifact. A local installer must not sign whatever
  it finds. The writable version receipt, install journal, health response and cooperative
  locks remain useful for recovery, not for granting trust.
- Define and prove the sealed runtime format first. The current install builds a relocatable
  virtual environment and uses a separate managed Python. A signed wrapper alone says
  nothing about the interpreter, native extensions, standard library, application modules,
  startup hooks or bytecode. No mutable search paths, cache inputs or unverified helpers
  can participate in release execution, including the staged schema probe.
- Require stable, protected execution bytes throughout use, including later imports.
  Checking a path and then reopening it is insufficient. Verify the signed native entry,
  intended signer and identity for every supported slice; enforce the actual child's
  identity before execution. A launchd constraint for MaxAgent alone is not that proof.
  If these properties cannot be established, the release route must remain unavailable.
- The development symlink must stay intact. Only a separate, signed development identity
  may select that path, without production grants, data or vault access. A symlink or
  environment switch cannot select development in a release build.
- Prove normal install, interrupted upgrade, signed rollback and out-of-policy refusal
  in an isolated macOS fixture, including the actual launcher, child, signals and locks.
  The existing install smoke uses Python directly; it does not prove child identity.
  Even a verified launch would confer no vault access or owner consent.

References: [Apple static verification limits](https://developer.apple.com/documentation/security/secstaticcodecheckvalidity(_:_:_:)),
[launch constraints](https://developer.apple.com/documentation/security/applying-launch-environment-and-library-constraints),
[Python startup processing](https://docs.python.org/3.13/library/site.html).
