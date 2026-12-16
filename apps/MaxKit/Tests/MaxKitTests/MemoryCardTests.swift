import Foundation
import XCTest
@testable import MaxKit

/// The Identity, Soul and Memory card palette: one pure mapping from a document to
/// its gradient stops, glyph and grain, shared by the iPhone profile and
/// the Mac inspector. The stops are the design's card tokens, so white
/// (`cardText`) text on them clears 4.5:1 in light and dark mode alike.
final class MemoryCardTests: XCTestCase {

    func testIdentityPaletteIsTheSlateGradient() {
        let palette = memoryCardPalette(for: .identity)
        XCTAssertEqual(
            palette.stops,
            [
                MemoryCardStop(token: .identityCardStart, location: 0),
                MemoryCardStop(token: .identityCardMiddle, location: 0.5),
                MemoryCardStop(token: .identityCardEnd, location: 1),
            ]
        )
        XCTAssertEqual(palette.grainSeed, 0x2545F4914F6CDD1D)
        XCTAssertEqual(memoryCardIcon(for: .identity), .fingerprint)
    }

    /// Found merging main into the IDENTITY.md branch (task 540): the branch
    /// matched `.unknown` with `.identity` first, so a newer engine's file took
    /// the Identity slate and fingerprint instead of main's generic card.
    func testUnknownFileKeepsTheGenericMemoryCard() {
        let file = MemoryDocumentFile(rawValue: "a_value_from_the_future")
        XCTAssertEqual(memoryCardPalette(for: file), memoryCardPalette(for: .memory))
        XCTAssertEqual(memoryCardIcon(for: file), .fileText)
        XCTAssertEqual(memoryCardSubtitle(for: file, locale: Locale(identifier: "en_US")), "Memory file")
    }

    func testSoulPaletteIsTheRoseGradient() {
        let palette = memoryCardPalette(for: .soul)
        XCTAssertEqual(
            palette.stops,
            [
                MemoryCardStop(token: .soulCardStart, location: 0),
                MemoryCardStop(token: .soulCardMiddle, location: 0.5),
                MemoryCardStop(token: .soulCardEnd, location: 1),
            ]
        )
        XCTAssertEqual(palette.grainSeed, 0x9E3779B97F4A7C15)
        XCTAssertEqual(memoryCardIcon(for: .soul), .heartFilled)
    }

    func testMemoryPaletteIsTheOliveGradient() {
        let palette = memoryCardPalette(for: .memory)
        XCTAssertEqual(
            palette.stops,
            [
                MemoryCardStop(token: .memoryCardStart, location: 0),
                MemoryCardStop(token: .memoryCardMiddle, location: 0.55),
                MemoryCardStop(token: .memoryCardEnd, location: 1),
            ]
        )
        XCTAssertEqual(palette.grainSeed, 0xC2B2AE3D27D4EB4F)
        XCTAssertEqual(memoryCardIcon(for: .memory), .chatFilled)
    }

    func testCardTextClearsContrastOnEveryStopInBothAppearances() {
        let cardText = MaxTheme.ColorToken.cardText.pair
        for file in MemoryDocumentFile.allCases {
            for stop in memoryCardPalette(for: file).stops {
                let pair = stop.token.pair
                XCTAssertEqual(pair.light, pair.dark, "\(file.title) \(stop.token) changes with appearance")
                XCTAssertGreaterThanOrEqual(
                    MaxContrast.ratio(cardText.light, pair.light), 4.5,
                    "\(file.title) light stop \(stop.token)"
                )
                XCTAssertGreaterThanOrEqual(
                    MaxContrast.ratio(cardText.dark, pair.dark), 4.5,
                    "\(file.title) dark stop \(stop.token)"
                )
            }
        }
    }

    /// The exact stops the iPhone cards shipped with, pinned so sharing the
    /// cards with the Mac never shifts the iPhone's colors.
    func testCardStopsKeepTheIPhoneColors() {
        XCTAssertEqual(
            memoryCardPalette(for: .soul).stops.map { $0.token.pair.light },
            ["#5E4650", "#7D5A66", "#8C6B7A"]
        )
        XCTAssertEqual(
            memoryCardPalette(for: .memory).stops.map { $0.token.pair.light },
            ["#3F4626", "#56602F", "#6E7838"]
        )
    }

    /// The subtitle and date sit at `memoryCardMetaOpacity` over the gradient;
    /// blended that way they still clear 4.5:1 on every stop. (At 0.85 the
    /// lightest stops fall to about 3.9:1.)
    func testCardMetaTextClearsContrastOnEveryStop() {
        let cardText = MaxTheme.ColorToken.cardText.pair
        for file in MemoryDocumentFile.allCases {
            for stop in memoryCardPalette(for: file).stops {
                for (text, background) in [
                    (cardText.light, stop.token.pair.light),
                    (cardText.dark, stop.token.pair.dark),
                ] {
                    let blended = Self.blended(text, over: background, opacity: memoryCardMetaOpacity)
                    XCTAssertGreaterThanOrEqual(
                        MaxContrast.ratio(blended, background), 4.5,
                        "\(file.title) meta on \(stop.token)"
                    )
                }
            }
        }
    }

    private static func blended(_ foreground: String, over background: String, opacity: Double) -> String {
        let front = MaxHex.components(foreground)
        let back = MaxHex.components(background)
        func channel(_ front: Double, _ back: Double) -> Int {
            Int(((front * opacity + back * (1 - opacity)) * 255).rounded())
        }
        return String(
            format: "#%02X%02X%02X",
            channel(front.red, back.red), channel(front.green, back.green),
            channel(front.blue, back.blue)
        )
    }

    func testCardAccessibilityTextReadsTitleFirstLineAndUpdate() {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "Europe/Helsinki")!
        let now = ISO8601DateFormatter().date(from: "2026-12-10T08:40:00Z")!
        XCTAssertEqual(
            memoryCardAccessibilityText(
                file: .soul, content: "Plain words.\nMore.", issue: nil,
                updatedAt: "2026-12-10T08:39:30Z", now: now, calendar: calendar,
                locale: Locale(identifier: "en_US")
            ),
            "\(MemoryDocumentFile.soul.title). Plain words. Updated just now"
        )
        XCTAssertEqual(
            memoryCardAccessibilityText(
                file: .memory, content: nil, issue: "Max is not running.",
                updatedAt: nil, now: now, calendar: calendar,
                locale: Locale(identifier: "en_US")
            ),
            "\(MemoryDocumentFile.memory.title). Max is not running."
        )
    }

    /// UI tests find a card by this identifier, never by visible words, so
    /// it names the document and nothing localized.
    func testCardAccessibilityIdentifiersNameTheDocument() {
        XCTAssertEqual(memoryCardAccessibilityIdentifier(for: .identity), "memory-card-identity")
        XCTAssertEqual(memoryCardAccessibilityIdentifier(for: .soul), "memory-card-soul")
        XCTAssertEqual(memoryCardAccessibilityIdentifier(for: .memory), "memory-card-memory")
    }

    func testCardSubtitlesInEnglishAndTurkish() {
        let english = Locale(identifier: "en_US")
        let turkish = Locale(identifier: "tr")
        XCTAssertEqual(memoryCardSubtitle(for: .identity, locale: english), "Name and character")
        XCTAssertEqual(memoryCardSubtitle(for: .soul, locale: english), "Who Max is")
        XCTAssertEqual(memoryCardSubtitle(for: .memory, locale: english), "What Max knows")
        XCTAssertEqual(memoryCardSubtitle(for: .identity, locale: turkish), "Adı ve karakteri")
        XCTAssertEqual(memoryCardSubtitle(for: .soul, locale: turkish), "Max kimdir")
        XCTAssertEqual(memoryCardSubtitle(for: .memory, locale: turkish), "Max’in bildikleri")
    }
}
