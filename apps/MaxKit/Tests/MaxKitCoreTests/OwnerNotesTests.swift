import XCTest
@testable import MaxKitCore

final class OwnerNotesTests: XCTestCase {

    func testSectionHasHeadingAndNameBullet() {
        let section = ownerNotesSection(name: "Ada", addressForm: nil)
        XCTAssertEqual(
            section,
            "## Owner\n- Name: Ada. Call the owner by this name."
        )
    }

    func testSectionNamesTheChosenAddressForm() {
        let informal = ownerNotesSection(name: "Ada", addressForm: .informal)
        XCTAssertTrue(informal.hasSuffix("informal “sen” when you write Turkish."))
        let formal = ownerNotesSection(name: "Ada", addressForm: .formal)
        XCTAssertTrue(formal.hasSuffix("formal “siz” when you write Turkish."))
        XCTAssertEqual(informal.split(separator: "\n").count, 3)
    }

    func testNameIsTrimmedAndCollapsedToOneLine() {
        XCTAssertEqual(ownerNotesName(fromInput: "  Ada \n Lovelace\t"), "Ada Lovelace")
        XCTAssertEqual(ownerNotesName(fromInput: "Ada\n## Owner\n- injected"), "Ada ## Owner - injected")
    }

    func testEmptyNameIsNil() {
        XCTAssertNil(ownerNotesName(fromInput: ""))
        XCTAssertNil(ownerNotesName(fromInput: " \n\t "))
    }

    func testLongNameIsCut() {
        let name = ownerNotesName(fromInput: String(repeating: "a", count: 200))
        XCTAssertEqual(name?.count, ownerNameLimit)
    }

    func testOwnerHeadingIsFoundAtAnyLevelAndCase() {
        XCTAssertTrue(memoryHasOwnerNotes(content: "# Notes\n\n## Owner\n- Name: Ada"))
        XCTAssertTrue(memoryHasOwnerNotes(content: "### owner  \n- x"))
        XCTAssertFalse(memoryHasOwnerNotes(content: "# Notes\n- The owner likes tea\n## Ownership"))
        XCTAssertFalse(memoryHasOwnerNotes(content: ""))
    }

    func testSectionIsAppendedAfterExistingNotes() {
        let section = ownerNotesSection(name: "Ada", addressForm: nil)
        let result = memoryAddingOwnerNotes(content: "# Memory\n- likes tea\n\n\n", section: section)
        XCTAssertEqual(result, "# Memory\n- likes tea\n\n\(section)\n")
        XCTAssertTrue(memoryHasOwnerNotes(content: result))
    }

    func testSectionIntoEmptyMemoryIsJustTheSection() {
        let section = ownerNotesSection(name: "Ada", addressForm: nil)
        XCTAssertEqual(memoryAddingOwnerNotes(content: " \n", section: section), section + "\n")
    }

    func testTurkishIsRecognisedFromTheLanguageCode() {
        XCTAssertTrue(appLanguageIsTurkish(languageCode: "tr"))
        XCTAssertTrue(appLanguageIsTurkish(languageCode: "tr-TR"))
        XCTAssertFalse(appLanguageIsTurkish(languageCode: "en"))
        XCTAssertFalse(appLanguageIsTurkish(languageCode: ""))
    }
}
