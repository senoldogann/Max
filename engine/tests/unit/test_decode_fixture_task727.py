"""The decode-fixture capture is what CI says it is (task 727).

Found by dot's audit of main d7a237a5: the Skills compatibility lane
passed ``--capture-skills-test-harness`` but ``main`` never forwarded it,
so the lane captured no Skills routes and stayed green; and the attachment
fixture PNG carried a wrong IDAT checksum, so no real decoder could read it.
"""

import struct
import sys
import zlib
from pathlib import Path

import pytest

REPO = Path(__file__).parents[3]
sys.path.insert(0, str(REPO / "engine" / "scripts"))
import capture_decode_fixtures  # noqa: E402
from decode_fixture_card_picture import (  # noqa: E402
    _FIXTURE_PNG as CARD_PNG,  # pyright: ignore[reportPrivateUsage]
)
from decode_fixture_routes import (  # noqa: E402
    _FIXTURE_PNG as ATTACHMENT_PNG,  # pyright: ignore[reportPrivateUsage]
)

_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _chunks(png: bytes) -> list[tuple[bytes, bytes, int]]:
    assert png.startswith(_SIGNATURE)
    chunks: list[tuple[bytes, bytes, int]] = []
    offset = len(_SIGNATURE)
    while offset < len(png):
        (length,) = struct.unpack(">I", png[offset : offset + 4])
        kind = png[offset + 4 : offset + 8]
        data = png[offset + 8 : offset + 8 + length]
        (crc,) = struct.unpack(">I", png[offset + 8 + length : offset + 12 + length])
        chunks.append((kind, data, crc))
        offset += 12 + length
    return chunks


@pytest.mark.parametrize("png", [ATTACHMENT_PNG, CARD_PNG], ids=["attachment", "card"])
def test_fixture_pngs_have_valid_checksums_and_image_data(png: bytes) -> None:
    chunks = _chunks(png)
    for kind, data, crc in chunks:
        assert zlib.crc32(kind + data) == crc, kind
    image_data = b"".join(data for kind, data, _crc in chunks if kind == b"IDAT")
    assert zlib.decompress(image_data)
    assert [kind for kind, _data, _crc in chunks][-1] == b"IEND"


def _captured_skills(monkeypatch: pytest.MonkeyPatch, out: Path, extra: list[str]) -> bool:
    seen: list[bool] = []

    def fake_capture(
        engine_dir: Path,
        out: Path,
        expect_api: int,
        port: int,
        tailnet: int,
        *,
        skills: bool,
        reference_openapi: Path | None,
    ) -> None:
        seen.append(skills)

    monkeypatch.setattr(capture_decode_fixtures, "capture", fake_capture)
    argv = ["--engine-dir", "engine", "--out", str(out), "--expect-api", "1", *extra]
    assert capture_decode_fixtures.main(argv) == 0
    return seen == [True]


def test_main_forwards_the_skills_harness_flag(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    out = tmp_path / "fixtures"
    assert _captured_skills(monkeypatch, out, ["--capture-skills-test-harness"])
    assert not _captured_skills(monkeypatch, out, [])
