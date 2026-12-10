import CoreGraphics
import Testing

@testable import DeskTileCore

@Suite struct QuitButtonTests {
    static let tile = CGRect(x: 0, y: 0, width: 158, height: 158)

    @Test func theRectSitsEightPointsInFromTheTopRight() {
        #expect(QuitButton.rect(in: Self.tile) == CGRect(x: 132, y: 132, width: 18, height: 18))
    }

    @Test(arguments: [
        CGPoint(x: 132, y: 132), CGPoint(x: 150, y: 150), CGPoint(x: 132, y: 150),
        CGPoint(x: 150, y: 132), CGPoint(x: 141, y: 141),
    ])
    func pointsOnTheEdgesAndInsideAreOnTheX(_ point: CGPoint) {
        #expect(QuitButton.contains(point, in: Self.tile))
    }

    @Test(arguments: [
        CGPoint(x: 131.9, y: 141), CGPoint(x: 150.1, y: 141), CGPoint(x: 141, y: 131.9),
        CGPoint(x: 141, y: 150.1), CGPoint(x: 79, y: 79), CGPoint(x: 154, y: 154),
    ])
    func pointsOutsideAreOffTheX(_ point: CGPoint) {
        #expect(!QuitButton.contains(point, in: Self.tile))
    }

    @Test func aClickDownAndUpOnTheXQuits() {
        #expect(PressOutcome(downOnQuit: true, upOnQuit: true, isClick: true) == .quit)
    }

    @Test func aClickDownOnTheXAndUpOffItDoesNothing() {
        #expect(PressOutcome(downOnQuit: true, upOnQuit: false, isClick: true) == .nothing)
    }

    @Test(arguments: [false, true])
    func aClickDownOffTheXOpens(_ upOnQuit: Bool) {
        #expect(PressOutcome(downOnQuit: false, upOnQuit: upOnQuit, isClick: true) == .open)
    }

    @Test(arguments: [(true, true), (true, false), (false, true), (false, false)])
    func aDragDoesNothingWhereverItStarted(_ downOnQuit: Bool, _ upOnQuit: Bool) {
        #expect(
            PressOutcome(downOnQuit: downOnQuit, upOnQuit: upOnQuit, isClick: false) == .nothing)
    }

    @Test func aDragFromTheXIsADragNotAQuit() {
        let tile = Self.tile
        var press = ClickGesture(down: CGPoint(x: 141, y: 141))
        press.moved(to: CGPoint(x: 141, y: 120))
        press.moved(to: CGPoint(x: 141, y: 141))
        let outcome = PressOutcome(
            downOnQuit: QuitButton.contains(press.down, in: tile),
            upOnQuit: QuitButton.contains(CGPoint(x: 141, y: 141), in: tile),
            isClick: press.isClick)
        #expect(outcome == .nothing)
    }
}
