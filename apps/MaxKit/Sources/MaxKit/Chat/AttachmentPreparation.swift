import Foundation
import ImageIO
import UniformTypeIdentifiers

/// One picked file after preparation: the bytes that are uploaded,
/// under the name and type they are uploaded as. An image is always
/// a JPEG here, whatever was picked.
struct PreparedAttachment: Equatable, Sendable {
    var name: String
    var kind: AttachmentKind
    var data: Data
    var contentType: String
    var width: Int? = nil
    var height: Int? = nil
    /// A small JPEG for an image chip's thumbnail; nil for a file.
    var previewData: Data? = nil
}

/// Why preparation refused a picked file, in the words the chip
/// shows. The engine checks the same limits again and is the
/// authority; these only keep a doomed upload from starting.
enum AttachmentPreparationFailure: Error, Equatable, Sendable {
    case unsupported
    case tooLarge(limitBytes: Int)
    case unreadable

    var ownerText: String {
        switch self {
        case .unsupported:
            String(localized: "This file type is not supported.", bundle: .module)
        case .tooLarge(let limitBytes):
            String(
                localized: "This file is too large. The limit is \(byteSizeText(limitBytes)).",
                bundle: .module
            )
        case .unreadable:
            String(localized: "Could not attach the file. Try again.", bundle: .module)
        }
    }
}

/// A byte count as the owner reads it, for the too-large line. The
/// format follows the current locale, like the chip's size.
func byteSizeText(_ bytes: Int) -> String {
    Int64(bytes).formatted(.byteCount(style: .file))
}

/// Prepares one picked file for upload, off the main actor: an
/// image in any format ImageIO reads (HEIC included) is decoded,
/// its orientation baked into the pixels, downscaled to the limit's
/// longest edge and re-encoded as JPEG, which strips EXIF and GPS
/// with everything else that is not pixels; a PDF and a text file
/// are validated as they are. The kind is decided from the bytes,
/// never the name, as the engine's sniffing decides it: a renamed
/// executable is unsupported whatever it is called.
func prepareAttachment(
    _ picked: PickedAttachment, limits: AttachmentPreparationLimits
) -> Result<PreparedAttachment, AttachmentPreparationFailure> {
    // Empty bytes are the picker's marker for a file it could not
    // read or would not read at its size; neither is an upload.
    guard !picked.data.isEmpty, !Task.isCancelled else {
        return .failure(.unreadable)
    }
    if picked.data.starts(with: [0x25, 0x50, 0x44, 0x46, 0x2D]) {  // "%PDF-"
        return preparePDF(picked, limits: limits)
    }
    if let source = CGImageSourceCreateWithData(picked.data as CFData, nil),
        let type = CGImageSourceGetType(source).flatMap({ UTType($0 as String) }),
        type.conforms(to: .image)
    {
        return prepareImage(picked, source: source, limits: limits)
    }
    return prepareText(picked, limits: limits)
}

/// A PDF goes as it is, within its size limit. The page limits are
/// the engine's to enforce at the claim; nothing here counts pages.
private func preparePDF(
    _ picked: PickedAttachment, limits: AttachmentPreparationLimits
) -> Result<PreparedAttachment, AttachmentPreparationFailure> {
    guard picked.data.count <= limits.pdfMaxBytes else {
        return .failure(.tooLarge(limitBytes: limits.pdfMaxBytes))
    }
    return .success(PreparedAttachment(
        name: picked.name, kind: .pdf, data: picked.data,
        contentType: "application/pdf"
    ))
}

/// A text file goes as it is when its suffix is allow-listed, its
/// size is within the limit and its bytes are the UTF-8 text the
/// engine accepts: no control characters beyond tab and newline.
private func prepareText(
    _ picked: PickedAttachment, limits: AttachmentPreparationLimits
) -> Result<PreparedAttachment, AttachmentPreparationFailure> {
    let suffix = "." + (picked.name as NSString).pathExtension.lowercased()
    guard limits.textSuffixes.contains(suffix) else { return .failure(.unsupported) }
    guard picked.data.count <= limits.textMaxBytes else {
        return .failure(.tooLarge(limitBytes: limits.textMaxBytes))
    }
    guard isAttachableText(picked.data) else { return .failure(.unsupported) }
    return .success(PreparedAttachment(
        name: picked.name, kind: .text, data: picked.data,
        contentType: textContentType(suffix: suffix)
    ))
}

/// The engine's text rule, mirrored so a file it would refuse
/// fails on the chip instead of after the upload.
func isAttachableText(_ data: Data) -> Bool {
    guard !data.contains(0), let text = String(data: data, encoding: .utf8) else {
        return false
    }
    return text.unicodeScalars.allSatisfy {
        $0 == "\t" || $0 == "\n" || $0 == "\r" || ($0.value >= 0x20 && $0.value != 0x7F)
    }
}

/// The stored type of an allow-listed text suffix, as the engine
/// lists them; anything else the limits name goes as plain text.
private func textContentType(suffix: String) -> String {
    switch suffix {
    case ".md", ".markdown": "text/markdown"
    case ".csv": "text/csv"
    case ".json": "application/json"
    default: "text/plain"
    }
}

/// An image becomes a JPEG at the limit's longest edge: decoded
/// with its orientation applied, flattened on white when it has
/// transparency, and encoded at the first quality step that fits
/// the size limit. A picture smaller than the limit is never
/// upscaled to it, and one that fits at no quality steps its edge
/// down before it is refused as too large. The name's extension
/// follows the bytes.
private func prepareImage(
    _ picked: PickedAttachment, source: CGImageSource,
    limits: AttachmentPreparationLimits
) -> Result<PreparedAttachment, AttachmentPreparationFailure> {
    guard let dimensions = saneImageDimensions(source) else {
        return .failure(.unreadable)
    }
    let longestEdge = max(dimensions.width, dimensions.height)
    var edge = min(limits.imageMaxEdgePx, longestEdge)
    guard edge > 0 else { return .failure(.unreadable) }
    while true {
        guard !Task.isCancelled else { return .failure(.unreadable) }
        guard let decoded = thumbnail(from: source, maxPixelSize: edge)
        else { return .failure(.unreadable) }
        let image = flattenedOnWhite(decoded)
        for quality in [0.85, 0.7, 0.55, 0.4, 0.25] {
            guard !Task.isCancelled else { return .failure(.unreadable) }
            guard let data = jpegData(image, quality: quality) else {
                return .failure(.unreadable)
            }
            guard data.count <= limits.imageMaxBytes else { continue }
            return .success(PreparedAttachment(
                name: jpegName(for: picked.name), kind: .image, data: data,
                contentType: "image/jpeg", width: image.width, height: image.height,
                previewData: previewJPEG(from: source, longestEdge: longestEdge)
            ))
        }
        // No quality fit at this edge: step the edge down and try
        // again, until a further step would leave a picture too
        // small to be worth sending.
        let stepped = edge * 3 / 4
        guard stepped >= 64, stepped < edge else {
            return .failure(.tooLarge(limitBytes: limits.imageMaxBytes))
        }
        edge = stepped
    }
}

/// A small file can declare enormous dimensions; refuse before
/// decoding rather than letting a picked file spend the device's
/// memory. Fail-closed: an image whose dimensions cannot be read,
/// or read as nothing or less, is refused too. The bounds leave
/// room for a phone camera's largest stills, which the downscale
/// then reduces.
private func saneImageDimensions(
    _ source: CGImageSource
) -> (width: Int, height: Int)? {
    guard let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil)
        as? [CFString: Any],
        let width = properties[kCGImagePropertyPixelWidth] as? Int,
        let height = properties[kCGImagePropertyPixelHeight] as? Int,
        width > 0, height > 0, width <= 16_384, height <= 16_384,
        width * height <= 120_000_000
    else { return nil }
    return (width, height)
}

/// One frame decoded at a longest edge, orientation baked in; an
/// animated image gives its first frame.
private func thumbnail(from source: CGImageSource, maxPixelSize: Int) -> CGImage? {
    let options: [CFString: Any] = [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceCreateThumbnailWithTransform: true,
        kCGImageSourceThumbnailMaxPixelSize: maxPixelSize,
        kCGImageSourceShouldCacheImmediately: true,
    ]
    return CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary)
}

/// The chip's thumbnail: the same decode at chip size, as JPEG,
/// never upscaling a picture smaller than the chip.
private func previewJPEG(from source: CGImageSource, longestEdge: Int) -> Data? {
    thumbnail(from: source, maxPixelSize: min(256, longestEdge))
        .flatMap { jpegData($0, quality: 0.7) }
}

/// A transparent image flattened on white, so the JPEG keeps the
/// picture the owner saw instead of black where the alpha was.
/// An opaque image is returned as it is.
private func flattenedOnWhite(_ image: CGImage) -> CGImage {
    switch image.alphaInfo {
    case .none, .noneSkipFirst, .noneSkipLast:
        return image
    default:
        break
    }
    guard let context = CGContext(
        data: nil, width: image.width, height: image.height,
        bitsPerComponent: 8, bytesPerRow: 0,
        space: CGColorSpaceCreateDeviceRGB(),
        bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue
    ) else { return image }
    context.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
    context.fill(CGRect(x: 0, y: 0, width: image.width, height: image.height))
    context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
    return context.makeImage() ?? image
}

/// The image encoded as JPEG at one quality, with no metadata:
/// ImageIO writes only the pixels it is given.
private func jpegData(_ image: CGImage, quality: Double) -> Data? {
    let data = NSMutableData()
    guard let destination = CGImageDestinationCreateWithData(
        data as CFMutableData, UTType.jpeg.identifier as CFString, 1, nil
    ) else { return nil }
    let options: [CFString: Any] = [kCGImageDestinationLossyCompressionQuality: quality]
    CGImageDestinationAddImage(destination, image, options as CFDictionary)
    guard CGImageDestinationFinalize(destination) else { return nil }
    return data as Data
}

/// The picked name with a JPEG extension, since the bytes are
/// JPEG now whatever was picked. A name with no base keeps the
/// extension alone replaced by a plain photo name.
func jpegName(for name: String) -> String {
    let base = (name as NSString).deletingPathExtension
    return (base.isEmpty ? "Photo" : base) + ".jpg"
}
