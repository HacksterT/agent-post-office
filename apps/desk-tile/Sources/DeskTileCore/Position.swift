import CoreGraphics
import Foundation

/// Saves and restores the tile's top-left corner in its own defaults suite, so
/// the place survives a restart whatever bundle runs the binary. Screen
/// coordinates grow upward, so the top-left corner is (minX, maxY). A change
/// of size keeps that corner; only a drag by the owner saves it.
public enum TilePosition {
    public static let suiteName = "postoffice.desk-tile"
    public static let inset: CGFloat = 20
    static let xKey = "topLeftX"
    static let yKey = "topLeftY"
    /// The bottom-left origin of a 158 by 158 tile, saved before the tile
    /// could grow; read only when the top-left keys are missing.
    static let oldXKey = "originX"
    static let oldYKey = "originY"

    public static func save(topLeft: CGPoint, to defaults: UserDefaults) {
        defaults.set(Double(topLeft.x), forKey: xKey)
        defaults.set(Double(topLeft.y), forKey: yKey)
    }

    /// The saved top-left corner when a tile of `size` there meets some
    /// screen's visible frame; otherwise, or with nothing saved, the default.
    public static func restore(
        from defaults: UserDefaults, size: CGSize, visibleFrames: [CGRect],
        mainVisibleFrame: CGRect
    ) -> CGPoint {
        if let topLeft = saved(in: defaults) {
            let frame = Self.frame(topLeft: topLeft, size: size)
            if visibleFrames.contains(where: { $0.intersects(frame) }) {
                return topLeft
            }
        }
        return defaultTopLeft(size: size, mainVisibleFrame: mainVisibleFrame)
    }

    private static func saved(in defaults: UserDefaults) -> CGPoint? {
        if let x = defaults.object(forKey: xKey) as? Double,
            let y = defaults.object(forKey: yKey) as? Double
        {
            return CGPoint(x: x, y: y)
        }
        if let x = defaults.object(forKey: oldXKey) as? Double,
            let y = defaults.object(forKey: oldYKey) as? Double
        {
            return CGPoint(x: x, y: y + TileLayout.side)
        }
        return nil
    }

    /// The top-left corner that puts a tile of `size` 20 points in from the
    /// top-right corner of the main screen's visible frame.
    public static func defaultTopLeft(size: CGSize, mainVisibleFrame: CGRect) -> CGPoint {
        CGPoint(
            x: mainVisibleFrame.maxX - inset - size.width, y: mainVisibleFrame.maxY - inset)
    }

    /// The frame of a tile of `size` whose top-left corner is `topLeft`.
    public static func frame(topLeft: CGPoint, size: CGSize) -> CGRect {
        CGRect(x: topLeft.x, y: topLeft.y - size.height, width: size.width, height: size.height)
    }

    /// The frame of a tile of `size` anchored at `topLeft`, moved up or left
    /// just enough to fit the visible frame of the screen it is on, but never
    /// above or left of that frame. The screen is the one holding the
    /// top-left corner, else the one the frame overlaps most; with none the
    /// frame stays where it is.
    public static func frame(topLeft: CGPoint, size: CGSize, visibleFrames: [CGRect]) -> CGRect {
        var frame = Self.frame(topLeft: topLeft, size: size)
        let holding = visibleFrames.first {
            topLeft.x >= $0.minX && topLeft.x <= $0.maxX && topLeft.y >= $0.minY
                && topLeft.y <= $0.maxY
        }
        let overlapping = visibleFrames.filter { $0.intersects(frame) }.max {
            area($0.intersection(frame)) < area($1.intersection(frame))
        }
        guard let screen = holding ?? overlapping else { return frame }
        if frame.maxX > screen.maxX {
            frame.origin.x = min(frame.minX, max(screen.minX, screen.maxX - size.width))
        }
        if frame.minY < screen.minY {
            let top = max(frame.maxY, min(screen.maxY, screen.minY + size.height))
            frame.origin.y = top - size.height
        }
        return frame
    }

    private static func area(_ rect: CGRect) -> CGFloat {
        rect.isNull ? 0 : rect.width * rect.height
    }
}
