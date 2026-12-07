import CoreGraphics
import Testing

@testable import DeskTileCore

@Suite struct ClickTests {
    @Test func aPressThatNeverMovesIsAClick() {
        #expect(ClickGesture(down: CGPoint(x: 100, y: 100)).isClick)
    }

    @Test(arguments: [
        CGPoint(x: 103, y: 100), CGPoint(x: 100, y: 97), CGPoint(x: 102, y: 102),
        CGPoint(x: 101.5, y: 101.5),
    ])
    func movingAtMostThreePointsIsAClick(_ point: CGPoint) {
        var press = ClickGesture(down: CGPoint(x: 100, y: 100))
        press.moved(to: point)
        #expect(press.isClick)
    }

    @Test(arguments: [
        CGPoint(x: 103.01, y: 100), CGPoint(x: 100, y: 96), CGPoint(x: 103, y: 103),
        CGPoint(x: 300, y: 40),
    ])
    func movingFurtherIsADrag(_ point: CGPoint) {
        var press = ClickGesture(down: CGPoint(x: 100, y: 100))
        press.moved(to: point)
        #expect(!press.isClick)
    }

    @Test func aDragThatComesBackStaysADrag() {
        var press = ClickGesture(down: CGPoint(x: 100, y: 100))
        press.moved(to: CGPoint(x: 150, y: 100))
        press.moved(to: CGPoint(x: 100, y: 100))
        #expect(!press.isClick)
    }
}
