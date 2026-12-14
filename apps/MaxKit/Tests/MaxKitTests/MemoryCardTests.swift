import Foundation
import XCTest
@testable import MaxKit

/// The Soul and Memory card palette: one pure mapping from a document to
/// its gradient stops, glyph and grain, shared by the iPhone profile and
/// the Mac inspector. The stops are the design's card tokens, so white
/// (`cardText`) text on them clears 4.5:1 in light and dark mode alike.
final class MemoryCardTests: XCTestCase {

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

    func testCardSubtitlesInEnglishAndTurkish() {
        let english = Locale(identifier: "en_US")
        let turkish = Locale(identifier: "tr")
        XCTAssertEqual(memoryCardSubtitle(for: .soul, locale: english), "Who Max is")
        XCTAssertEqual(memoryCardSubtitle(for: .memory, locale: english), "What Max knows")
        XCTAssertEqual(memoryCardSubtitle(for: .soul, locale: turkish), "Max kimdir")
        XCTAssertEqual(memoryCardSubtitle(for: .memory, locale: turkish), "Max’in bildikleri")
    }
}
