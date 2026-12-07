import AppKit

/// A borderless, non-activating panel that never becomes key or main, so
/// showing or dragging it never takes focus from the active app.
final class TileWindow: NSPanel {
    static let side: CGFloat = 158

    init(origin: NSPoint) {
        super.init(
            contentRect: NSRect(origin: origin, size: NSSize(width: Self.side, height: Self.side)),
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered, defer: false)
        backgroundColor = .clear
        isOpaque = false
        hasShadow = false
        hidesOnDeactivate = false
        // Just above the desktop icons, beneath every normal window.
        level = NSWindow.Level(rawValue: Int(CGWindowLevelForKey(.desktopIconWindow)) + 1)
        collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle]
        // TileView drags the window, so it can tell a click from a drag.
        isMovableByWindowBackground = false
    }

    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}
