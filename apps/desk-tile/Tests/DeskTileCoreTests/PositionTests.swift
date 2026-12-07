import CoreGraphics
import Foundation
import Testing

@testable import DeskTileCore

/// A defaults object that keeps its values in memory only, so no test writes
/// a preferences file.
private final class MemoryDefaults: UserDefaults, @unchecked Sendable {
    private var values: [String: Any] = [:]

    init() { super.init(suiteName: nil)! }

    override func object(forKey key: String) -> Any? { values[key] }
    override func set(_ value: Any?, forKey key: String) { values[key] = value }
    override func set(_ value: Double, forKey key: String) { values[key] = value }
    override func removeObject(forKey key: String) { values[key] = nil }
}

@Suite struct PositionTests {
    private let size = CGSize(width: 158, height: 158)
    private let main = CGRect(x: 0, y: 0, width: 1440, height: 875)
    private let second = CGRect(x: 1440, y: 0, width: 1920, height: 1055)

    @Test func theSuiteNameIsFixed() {
        #expect(TilePosition.suiteName == "postoffice.desk-tile")
    }

    @Test func aSavedOriginRoundTrips() {
        let defaults = MemoryDefaults()
        TilePosition.save(CGPoint(x: 1600, y: 300), to: defaults)
        let origin = TilePosition.restore(
            from: defaults, size: size, visibleFrames: [main, second],
            mainVisibleFrame: main)
        #expect(origin == CGPoint(x: 1600, y: 300))
    }

    @Test func nothingSavedGivesTheTopRightCorner() {
        let defaults = MemoryDefaults()
        let origin = TilePosition.restore(
            from: defaults, size: size, visibleFrames: [main], mainVisibleFrame: main)
        #expect(origin == CGPoint(x: 1440 - 20 - 158, y: 875 - 20 - 158))
    }

    @Test func aSavedFrameOffEveryScreenGivesTheTopRightCorner() {
        let defaults = MemoryDefaults()
        // On the second screen, which is no longer attached.
        TilePosition.save(CGPoint(x: 1600, y: 300), to: defaults)
        let origin = TilePosition.restore(
            from: defaults, size: size, visibleFrames: [main], mainVisibleFrame: main)
        #expect(origin == CGPoint(x: 1262, y: 697))
    }

    @Test func aFramePartlyOnAScreenIsKept() {
        let defaults = MemoryDefaults()
        TilePosition.save(CGPoint(x: -100, y: 10), to: defaults)
        let origin = TilePosition.restore(
            from: defaults, size: size, visibleFrames: [main], mainVisibleFrame: main)
        #expect(origin == CGPoint(x: -100, y: 10))
    }
}
