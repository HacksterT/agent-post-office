import CoreGraphics
import Foundation

/// Saves and restores the tile's origin in its own defaults suite, so the
/// place survives a restart whatever bundle runs the binary.
public enum TilePosition {
    public static let suiteName = "postoffice.desk-tile"
    public static let inset: CGFloat = 20
    static let xKey = "originX"
    static let yKey = "originY"

    public static func save(_ origin: CGPoint, to defaults: UserDefaults) {
        defaults.set(Double(origin.x), forKey: xKey)
        defaults.set(Double(origin.y), forKey: yKey)
    }

    /// The saved origin when its frame meets some screen's visible frame;
    /// otherwise, or with nothing saved, the default origin.
    public static func restore(
        from defaults: UserDefaults, size: CGSize, visibleFrames: [CGRect],
        mainVisibleFrame: CGRect
    ) -> CGPoint {
        if let x = defaults.object(forKey: xKey) as? Double,
            let y = defaults.object(forKey: yKey) as? Double
        {
            let frame = CGRect(origin: CGPoint(x: x, y: y), size: size)
            if visibleFrames.contains(where: { $0.intersects(frame) }) {
                return frame.origin
            }
        }
        return defaultOrigin(size: size, mainVisibleFrame: mainVisibleFrame)
    }

    /// The top-right corner of the main screen's visible frame, inset by 20
    /// points (screen coordinates grow upward).
    public static func defaultOrigin(size: CGSize, mainVisibleFrame: CGRect) -> CGPoint {
        CGPoint(
            x: mainVisibleFrame.maxX - inset - size.width,
            y: mainVisibleFrame.maxY - inset - size.height)
    }
}
