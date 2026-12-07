import CoreGraphics

/// One press on the tile, in screen points: a click while the mouse has stayed
/// within 3 points of where it went down, a drag once it has gone further.
public struct ClickGesture: Equatable, Sendable {
    public static let slop: CGFloat = 3

    public let down: CGPoint
    public private(set) var isClick = true

    public init(down: CGPoint) {
        self.down = down
    }

    /// Notes a mouse position; once past the slop the press stays a drag.
    public mutating func moved(to point: CGPoint) {
        if hypot(point.x - down.x, point.y - down.y) > Self.slop { isClick = false }
    }
}
