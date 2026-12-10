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

    @Test func aSavedTopLeftRoundTrips() {
        let defaults = MemoryDefaults()
        TilePosition.save(topLeft: CGPoint(x: 1600, y: 458), to: defaults)
        #expect(defaults.object(forKey: "topLeftX") as? Double == 1600)
        #expect(defaults.object(forKey: "topLeftY") as? Double == 458)
        let topLeft = TilePosition.restore(
            from: defaults, size: size, visibleFrames: [main, second],
            mainVisibleFrame: main)
        #expect(topLeft == CGPoint(x: 1600, y: 458))
        // A taller tile restores to the same top-left corner.
        let taller = TilePosition.restore(
            from: defaults, size: CGSize(width: 200, height: 262), visibleFrames: [main, second],
            mainVisibleFrame: main)
        #expect(taller == CGPoint(x: 1600, y: 458))
    }

    @Test func theOldOriginKeysRestoreToTheSameTopLeft() {
        let defaults = MemoryDefaults()
        // A 158 by 158 tile saved by its bottom-left origin before this change.
        defaults.set(1600.0, forKey: "originX")
        defaults.set(300.0, forKey: "originY")
        let topLeft = TilePosition.restore(
            from: defaults, size: CGSize(width: 180, height: 210), visibleFrames: [main, second],
            mainVisibleFrame: main)
        #expect(topLeft == CGPoint(x: 1600, y: 458))
        #expect(
            TilePosition.frame(topLeft: topLeft, size: size)
                == CGRect(x: 1600, y: 300, width: 158, height: 158))
    }

    @Test func theTopLeftKeysWinOverTheOldOnes() {
        let defaults = MemoryDefaults()
        defaults.set(1600.0, forKey: "originX")
        defaults.set(300.0, forKey: "originY")
        TilePosition.save(topLeft: CGPoint(x: 100, y: 500), to: defaults)
        let topLeft = TilePosition.restore(
            from: defaults, size: size, visibleFrames: [main, second], mainVisibleFrame: main)
        #expect(topLeft == CGPoint(x: 100, y: 500))
    }

    @Test func nothingSavedGivesTheTopRightCorner() {
        let defaults = MemoryDefaults()
        let topLeft = TilePosition.restore(
            from: defaults, size: size, visibleFrames: [main], mainVisibleFrame: main)
        #expect(topLeft == CGPoint(x: 1440 - 20 - 158, y: 875 - 20))
    }

    @Test func aSavedFrameOffEveryScreenGivesTheTopRightCorner() {
        let defaults = MemoryDefaults()
        // On the second screen, which is no longer attached.
        TilePosition.save(topLeft: CGPoint(x: 1600, y: 458), to: defaults)
        let topLeft = TilePosition.restore(
            from: defaults, size: size, visibleFrames: [main], mainVisibleFrame: main)
        #expect(topLeft == CGPoint(x: 1262, y: 855))
        // The same for old origin keys.
        let old = MemoryDefaults()
        old.set(1600.0, forKey: "originX")
        old.set(300.0, forKey: "originY")
        #expect(
            TilePosition.restore(
                from: old, size: size, visibleFrames: [main], mainVisibleFrame: main)
                == CGPoint(x: 1262, y: 855))
    }

    @Test func aFramePartlyOnAScreenIsKept() {
        let defaults = MemoryDefaults()
        TilePosition.save(topLeft: CGPoint(x: -100, y: 168), to: defaults)
        let topLeft = TilePosition.restore(
            from: defaults, size: size, visibleFrames: [main], mainVisibleFrame: main)
        #expect(topLeft == CGPoint(x: -100, y: 168))
    }

    @Test func aSizeChangeOnScreenKeepsTheTopLeftCorner() {
        let topLeft = CGPoint(x: 600, y: 700)
        for size in [
            CGSize(width: 158, height: 158), CGSize(width: 158, height: 210),
            CGSize(width: 240, height: 340),
        ] {
            let frame = TilePosition.frame(topLeft: topLeft, size: size, visibleFrames: [main])
            #expect(frame == CGRect(origin: CGPoint(x: 600, y: 700 - size.height), size: size))
            #expect(CGPoint(x: frame.minX, y: frame.maxY) == topLeft)
        }
    }

    @Test func aFrameThatRunsBelowTheScreenMovesUpJustEnough() {
        let frame = TilePosition.frame(
            topLeft: CGPoint(x: 600, y: 200), size: CGSize(width: 158, height: 262),
            visibleFrames: [main])
        #expect(frame == CGRect(x: 600, y: 0, width: 158, height: 262))
    }

    @Test func aFrameThatRunsRightOfTheScreenMovesLeftJustEnough() {
        let frame = TilePosition.frame(
            topLeft: CGPoint(x: 1262, y: 855), size: CGSize(width: 220, height: 158),
            visibleFrames: [main])
        #expect(frame == CGRect(x: 1220, y: 697, width: 220, height: 158))
    }

    @Test func aFrameTooBigForTheScreenStopsAtItsTopAndLeft() {
        let small = CGRect(x: 0, y: 25, width: 200, height: 200)
        let frame = TilePosition.frame(
            topLeft: CGPoint(x: 100, y: 100), size: CGSize(width: 240, height: 340),
            visibleFrames: [small])
        #expect(frame == CGRect(x: 0, y: 225 - 340, width: 240, height: 340))
    }

    @Test func theFrameFitsTheScreenItIsOn() {
        // On the second screen, whose visible frame runs lower than the main one's.
        let lower = CGRect(x: 1440, y: 40, width: 1920, height: 1015)
        let frame = TilePosition.frame(
            topLeft: CGPoint(x: 3200, y: 100), size: CGSize(width: 200, height: 200),
            visibleFrames: [main, lower])
        #expect(frame == CGRect(x: 3160, y: 40, width: 200, height: 200))
    }

    @Test func aFrameOffEveryScreenStaysPut() {
        let frame = TilePosition.frame(
            topLeft: CGPoint(x: 5000, y: 100), size: CGSize(width: 200, height: 200),
            visibleFrames: [main])
        #expect(frame == CGRect(x: 5000, y: -100, width: 200, height: 200))
    }

    @Test func framingWritesNothing() {
        let defaults = MemoryDefaults()
        TilePosition.save(topLeft: CGPoint(x: 600, y: 200), to: defaults)
        _ = TilePosition.frame(
            topLeft: CGPoint(x: 600, y: 200), size: CGSize(width: 158, height: 262),
            visibleFrames: [main])
        #expect(defaults.object(forKey: "topLeftY") as? Double == 200)
    }
}
