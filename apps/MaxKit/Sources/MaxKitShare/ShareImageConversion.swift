import Foundation
import ImageIO
import UniformTypeIdentifiers

/// An image ready for the attachment upload: the bytes to keep and
/// whether they are JPEG, so the caller can rename a converted
/// `.heic` to `.jpg`.
public struct ShareImage: Equatable, Sendable {
    public var data: Data
    public var isJPEG: Bool

    public var contentType: String { isJPEG ? "image/jpeg" : "image/png" }
}

/// The engine takes JPEG and PNG at most 2048 px on the long edge
/// and 5 MiB (`docs/composer-attachments.md`); a shared HEIC, an
/// oversized picture or one carrying EXIF/GPS is re-encoded here
/// as JPEG with the rotation baked in and the metadata left behind
/// (task 444). A clean JPEG or PNG inside the limits passes through
/// untouched, so the drain's retry uploads the very bytes the sheet
/// kept. Throws when the bytes are not a decodable image or no
/// quality fits the cap.
public func normalizedShareImage(_ data: Data) throws -> ShareImage {
    let options = [kCGImageSourceShouldCache: false] as CFDictionary
    guard let source = CGImageSourceCreateWithData(data as CFData, options),
        CGImageSourceGetCount(source) > 0,
        let type = CGImageSourceGetType(source).map({ UTType($0 as String) }),
        let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil)
            as? [CFString: Any]
    else { throw CocoaError(.fileReadCorruptFile) }
    let width = properties[kCGImagePropertyPixelWidth] as? Int ?? 0
    let height = properties[kCGImagePropertyPixelHeight] as? Int ?? 0
    let hasMetadata = properties[kCGImagePropertyGPSDictionary] != nil
        || carriesExifMetadata(properties[kCGImagePropertyExifDictionary])
    if type == .jpeg || type == .png, max(width, height) <= 2048,
        data.count <= 5 * 1024 * 1024, !hasMetadata
    {
        return ShareImage(data: data, isJPEG: type == .jpeg)
    }
    let thumbnailOptions =
        [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceShouldCacheImmediately: true,
            kCGImageSourceThumbnailMaxPixelSize: 2048,
        ] as [CFString: Any] as CFDictionary
    guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, thumbnailOptions)
    else { throw CocoaError(.fileReadCorruptFile) }
    for quality in [0.85, 0.7, 0.55, 0.4] {
        let encoded = NSMutableData()
        guard
            let destination = CGImageDestinationCreateWithData(
                encoded, UTType.jpeg.identifier as CFString, 1, nil
            )
        else { break }
        CGImageDestinationAddImage(
            destination, image,
            [kCGImageDestinationLossyCompressionQuality: quality] as CFDictionary
        )
        guard CGImageDestinationFinalize(destination) else { break }
        if encoded.length <= 5 * 1024 * 1024 {
            return ShareImage(data: encoded as Data, isJPEG: true)
        }
    }
    throw CocoaError(.fileReadTooLarge)
}

/// ImageIO synthesizes an `{Exif}` dictionary holding only what
/// describes the pixels (dimensions, color space, version tags) for
/// pictures that carry no EXIF at all, a freshly written PNG
/// included. Those keys are not metadata to strip; any other key
/// (dates, device, lens, settings) is.
private func carriesExifMetadata(_ exif: Any?) -> Bool {
    guard let exif = exif as? [CFString: Any] else { return false }
    let structural: Set<CFString> = [
        kCGImagePropertyExifPixelXDimension,
        kCGImagePropertyExifPixelYDimension,
        kCGImagePropertyExifColorSpace,
        kCGImagePropertyExifVersion,
        kCGImagePropertyExifComponentsConfiguration,
        kCGImagePropertyExifFlashPixVersion,
    ]
    return !Set(exif.keys).subtracting(structural).isEmpty
}

/// The name a converted image is shared under: the same name with a
/// `.jpg` extension, so the stored type and the name agree.
public func shareImageName(_ name: String, isJPEG: Bool) -> String {
    guard isJPEG else { return name }
    let base = (name as NSString).deletingPathExtension
    return (base.isEmpty ? "shared" : base) + ".jpg"
}
