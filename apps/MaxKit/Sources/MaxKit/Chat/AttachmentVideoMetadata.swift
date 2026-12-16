import AVFoundation
import Foundation

/// Video container and location-metadata rules (task 574 patch B
/// review), split from `AttachmentVideoPreparation.swift` for the
/// file-size rule: the `ftyp` brand that chooses the container, the
/// export ladder, and the fail-closed check that no location
/// metadata survives an export.

/// The stored media type a clip's `ftyp` major brand declares, or
/// nil when the header is not a well-formed `ftyp` box with a brand
/// the engine accepts. Mirrors the engine's sniffing
/// (`engine/src/maxd/attachments/sniff.py`): the major brand alone
/// decides, the M4V brands are MP4, `qt  ` is QuickTime, and the
/// audio/still/3GP brands are not video here. The name never makes
/// the container — a QuickTime clip named `.mp4` stays QuickTime.
func videoBrandContentType(header: Data, fileSize: Int) -> String? {
    let bytes = [UInt8](header.prefix(24))
    guard bytes.count >= 16, Array(bytes[4..<8]) == Array("ftyp".utf8) else {
        return nil
    }
    func bigEndian32(_ offset: Int) -> UInt64 {
        bytes[offset..<offset + 4].reduce(UInt64(0)) { ($0 << 8) | UInt64($1) }
    }
    var boxSize = bigEndian32(0)
    var brandOffset = 8
    if boxSize == 1 {
        // A 64-bit largesize follows the box type; the brand after it.
        guard bytes.count >= 24 else { return nil }
        boxSize = (bigEndian32(8) << 32) | bigEndian32(12)
        brandOffset = 16
    }
    // The whole box must lie inside the file, header and minor
    // version included, ending on a whole compatible brand.
    guard boxSize >= UInt64(brandOffset + 8), boxSize <= UInt64(fileSize),
        (boxSize - UInt64(brandOffset + 8)) % 4 == 0
    else { return nil }
    let brand = String(
        bytes: bytes[brandOffset..<brandOffset + 4], encoding: .isoLatin1
    ) ?? ""
    if brand == "qt  " { return "video/quicktime" }
    let mp4Brands: Set<String> = [
        "isom", "iso2", "iso3", "iso4", "iso5", "iso6", "avc1",
        "mp41", "mp42", "dash", "M4V ", "M4VH", "M4VP",
    ]
    return mp4Brands.contains(brand) ? "video/mp4" : nil
}

/// The stored media type of the clip at `url`, from its first bytes;
/// nil when they cannot be read or declare no accepted brand. The
/// caller holds any security scope the read needs.
func videoBrandContentType(sourceURL url: URL, fileSize: Int) -> String? {
    guard let handle = try? FileHandle(forReadingFrom: url) else { return nil }
    defer { try? handle.close() }
    guard let header = try? handle.read(upToCount: 24) else { return nil }
    return videoBrandContentType(header: header, fileSize: fileSize)
}

/// One rung of the export ladder.
enum VideoExportPresetKind: Equatable, Sendable {
    case passthrough
    case highest
    case medium
    case low

    var presetName: String {
        switch self {
        case .passthrough: AVAssetExportPresetPassthrough
        case .highest: AVAssetExportPresetHighestQuality
        case .medium: AVAssetExportPresetMediumQuality
        case .low: AVAssetExportPresetLowQuality
        }
    }
}

/// One planned export: the preset, and the container it writes.
struct VideoExportPlanAttempt: Equatable, Sendable {
    var kind: VideoExportPresetKind
    var contentType: String
    var pathExtension: String
}

/// The exports to try, best first, within the media types the
/// engine accepts. Passthrough only when it can be the answer: the
/// source already fits, its `ftyp` brand names an accepted
/// container, and it carries no metadata track (a timed-metadata
/// track can hold location the passthrough would keep). Otherwise
/// — and after a refused passthrough — the re-encode ladder,
/// highest to low, in MP4 when accepted else QuickTime: a source
/// over the limit is re-encoded down the ladder before it is
/// refused as too large, never refused on its source size alone.
func videoExportPlan(
    sourceSize: Int, limitBytes: Int, brandContentType: String?,
    hasMetadataTrack: Bool, acceptedMediaTypes: Set<String>
) -> [VideoExportPlanAttempt] {
    func attempt(_ kind: VideoExportPresetKind, _ contentType: String)
        -> VideoExportPlanAttempt
    {
        VideoExportPlanAttempt(
            kind: kind, contentType: contentType,
            pathExtension: contentType == "video/quicktime" ? "mov" : "mp4"
        )
    }
    var plan: [VideoExportPlanAttempt] = []
    if sourceSize <= limitBytes, !hasMetadataTrack, let brandContentType,
        acceptedMediaTypes.contains(brandContentType)
    {
        plan.append(attempt(.passthrough, brandContentType))
    }
    let reencode = ["video/mp4", "video/quicktime"].first {
        acceptedMediaTypes.contains($0)
    }
    if let reencode {
        for kind in [VideoExportPresetKind.highest, .medium, .low] {
            plan.append(attempt(kind, reencode))
        }
    }
    return plan
}

/// Whether one metadata item names location: by identifier, key or
/// key space — `location` (including the ISO 6709 identifier),
/// `gps`, `coordinate`, the QuickTime user-data `©xyz` key and its
/// `udta/©xyz` identifier — or by an ISO 6709 coordinate value
/// under any key. A plain `udta` item (a title, an encoder) is not
/// location; `udta` only counts beside a location key.
func isLocationMetadata(
    identifier: String?, key: String?, keySpace: String?, value: String?
) -> Bool {
    let fields = [identifier, key, keySpace].compactMap { $0?.lowercased() }
    for field in fields {
        if field.contains("location") || field.contains("gps")
            || field.contains("coordinate") || field.contains("©xyz")
        {
            return true
        }
        if field.contains("udta"),
            field.contains("xyz") || field.contains("loc")
        {
            return true
        }
    }
    if let key = key?.lowercased(), key == "xyz" { return true }
    return value.map(isISO6709Coordinate) ?? false
}

/// Whether a metadata value is an ISO 6709 coordinate string, as
/// QuickTime location items carry it: signed latitude and longitude
/// with decimals, optionally altitude and a trailing slash.
func isISO6709Coordinate(_ value: String) -> Bool {
    let pattern = #"^[+-]\d{2,3}\.\d{3,}[+-]\d{3}\.\d{3,}([+-]\d+(\.\d+)?)?/?$"#
    return value.range(of: pattern, options: .regularExpression) != nil
}

/// One metadata item's key as text: a string key as it is, a
/// FourCC number or data key decoded byte by byte (Latin-1, so the
/// `©` of `©xyz` survives), anything else nil.
func metadataKeyText(_ key: Any?) -> String? {
    switch key {
    case let text as String:
        return text
    case let number as NSNumber:
        let value = number.uint32Value
        let bytes = [24, 16, 8, 0].map { UInt8((value >> $0) & 0xFF) }
        return String(bytes: bytes, encoding: .isoLatin1)
    case let data as Data:
        return String(data: data, encoding: .isoLatin1)
    default:
        return nil
    }
}

/// Whether an exported clip still carries location metadata, or a
/// metadata track at all: asset and track metadata, common
/// metadata, and every metadata format each declares (QuickTime
/// user data and metadata, iTunes, ISO user data), plus any
/// timed-metadata track, whose samples could hold location this
/// check does not parse. Metadata that cannot be read counts as
/// carrying it — the check fails closed, like the image strip, so
/// a clip is refused rather than uploaded with its location.
func clipCarriesLocationMetadata(_ url: URL) async -> Bool {
    let asset = AVURLAsset(url: url)
    do {
        if !(try await asset.loadTracks(withMediaType: .metadata)).isEmpty {
            return true
        }
        var items = try await asset.load(.metadata)
        items += try await asset.load(.commonMetadata)
        for format in try await asset.load(.availableMetadataFormats) {
            items += try await asset.loadMetadata(for: format)
        }
        for track in try await asset.load(.tracks) {
            items += try await track.load(.metadata)
            items += try await track.load(.commonMetadata)
            for format in try await track.load(.availableMetadataFormats) {
                items += try await track.loadMetadata(for: format)
            }
        }
        return items.contains { item in
            isLocationMetadata(
                identifier: item.identifier?.rawValue,
                key: metadataKeyText(item.key),
                keySpace: item.keySpace?.rawValue,
                value: item.stringValue
            )
        }
    } catch {
        return true
    }
}
