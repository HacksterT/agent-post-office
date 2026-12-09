import CoreGraphics

/// The quit × in the tile's top-right corner, in tile view coordinates
/// (origin bottom left): 18 by 18 points, its top-right corner 8 points in
/// from the tile's top and right edges.
public enum QuitButton {
    public static let side: CGFloat = 18
    public static let inset: CGFloat = 8

    public static func rect(in bounds: CGRect) -> CGRect {
        CGRect(
            x: bounds.maxX - inset - side, y: bounds.maxY - inset - side,
            width: side, height: side)
    }

    /// True when the point is on the ×, its edges included.
    public static func contains(_ point: CGPoint, in bounds: CGRect) -> Bool {
        let rect = rect(in: bounds)
        return point.x >= rect.minX && point.x <= rect.maxX
            && point.y >= rect.minY && point.y <= rect.maxY
    }
}

/// What one press on the tile does once it is released.
public enum PressOutcome: Equatable, Sendable {
    case open
    case quit
    case nothing

    /// A click that went down and came up on the × quits; one that went down
    /// on the × and came up off it does nothing; one that went down off the ×
    /// opens. A drag does nothing, wherever it started.
    public init(downOnQuit: Bool, upOnQuit: Bool, isClick: Bool) {
        if !isClick {
            self = .nothing
        } else if !downOnQuit {
            self = .open
        } else {
            self = upOnQuit ? .quit : .nothing
        }
    }
}
