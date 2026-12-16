# Owner-selected Vault CSV review (task 312 draft)

This slice checks structure, not credentials. The standalone `VaultCSVShape`
target has no SwiftPM product. No app target depends on it; only its own
fixture tests do. The layouts and records in `VaultCSVShapeTests` are synthetic. They
do not establish support for an exporter, an export version, or a locale.

The caller supplies the expected layout. Headers must match in order; the
review never guesses from column count or keeps a good prefix of a bad file.
It accepts UTF-8 with an optional initial BOM, commas, doubled quotes, LF
and CRLF, including quoted newlines. It rejects NUL, malformed quotes,
bare CR, missing or extra columns, a header without records, more than
1 MiB total, more than 1,000 data records or a field over 16 KiB including
quotes. Only a record count or rejection comes back. No cell, path,
position or source error is returned, and the parser reads no file.

The count is **not** the number of entries eligible to save. Before wiring a
real import, choose exact layouts with versioned synthetic fixtures and
review eligible row types, field semantics and duplicate handling. Never
silently replace an existing entry. A shape match does not establish a
valid entry, ownership, consent or successful storage.

The [Vault contract](vault.md) still applies: the owner selects one export
in signed Max.app on the Mac; the native reader must bound the file before
allocating its contents. No background import, discovery, file copies, or
transfer to maxd. Import, mutation and reveal remain native; maxd may expose
read-only metadata and counts, never credential values. Enable storage only
after the task 309 runtime and native save path are separately verified.
This slice adds no live reader, storage, route, import or reveal.

Run the fixture suite with `swift test --package-path apps/MaxKit --filter VaultCSVReviewTests`.
