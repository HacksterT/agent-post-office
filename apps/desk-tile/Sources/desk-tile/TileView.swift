import AppKit
import DeskTileCore

/// The window's palette (`src/postoffice/window/window.css`).
enum Palette {
    static let wood = NSColor(srgbRed: 0x3b / 255, green: 0x26 / 255, blue: 0x18 / 255, alpha: 1)
    static let brass = NSColor(srgbRed: 0xd4 / 255, green: 0xb3 / 255, blue: 0x6a / 255, alpha: 1)
    static let paper = NSColor(srgbRed: 0xf3 / 255, green: 0xee / 255, blue: 0xe4 / 255, alpha: 1)
    static let stampRed = NSColor(
        srgbRed: 0x8e / 255, green: 0x1c / 255, blue: 0x2c / 255, alpha: 1)
}

/// The sign font: Avenir Next Condensed, else the system condensed font.
func signFont(size: CGFloat, weight: NSFont.Weight) -> NSFont {
    let name = weight == .regular ? "AvenirNextCondensed-Regular" : "AvenirNextCondensed-DemiBold"
    if let font = NSFont(name: name, size: size) { return font }
    let system = NSFont.systemFont(ofSize: size, weight: weight)
    let condensed = system.fontDescriptor.withSymbolicTraits(.condensed)
    return NSFont(descriptor: condensed, size: size) ?? system
}

/// Draws the tile: wood with a brass edge, then the rows or one status text.
/// Before the first glance answer `state` is nil and only the empty tile shows.
final class TileView: NSView {
    static let cornerRadius: CGFloat = 18
    static let edge: CGFloat = 3

    var state: DisplayState? {
        didSet {
            needsDisplay = true
            setAccessibilityValue(state?.accessibilityText)
        }
    }

    override var mouseDownCanMoveWindow: Bool { true }

    // VoiceOver reads the tile as one element: a fixed label, the state as its value.
    override func isAccessibilityElement() -> Bool { true }

    override func accessibilityRole() -> NSAccessibility.Role? { .staticText }

    override func accessibilityLabel() -> String? { "Post office" }

    override func draw(_ dirtyRect: NSRect) {
        let inset = Self.edge / 2
        let tile = NSBezierPath(
            roundedRect: bounds.insetBy(dx: inset, dy: inset),
            xRadius: Self.cornerRadius, yRadius: Self.cornerRadius)
        Palette.wood.setFill()
        tile.fill()
        Palette.brass.setStroke()
        tile.lineWidth = Self.edge
        tile.stroke()

        guard let state else { return }
        if case .rows(let rows) = state {
            drawRows(rows)
        } else if let status = state.status {
            drawStatus(status)
        }
    }

    private func drawRows(_ rows: [DisplayRow]) {
        let labelFont = signFont(size: 17, weight: .medium)
        let countFont = signFont(size: 22, weight: .medium)
        let left: CGFloat = 20
        let right = bounds.maxX - 18
        let rowHeight: CGFloat = 36
        var middle = bounds.midY + rowHeight
        for row in rows {
            if row.lit {
                let light = NSRect(x: left, y: middle - 4, width: 8, height: 8)
                Palette.stampRed.setFill()
                NSBezierPath(ovalIn: light).fill()
                Palette.paper.withAlphaComponent(0.6).setStroke()
                let ring = NSBezierPath(ovalIn: light.insetBy(dx: -0.5, dy: -0.5))
                ring.lineWidth = 1
                ring.stroke()
            }
            let label = NSAttributedString(
                string: row.label,
                attributes: [.font: labelFont, .foregroundColor: Palette.brass])
            label.draw(at: NSPoint(x: left + 16, y: middle - label.size().height / 2))
            let count = NSAttributedString(
                string: row.count,
                attributes: [.font: countFont, .foregroundColor: Palette.paper])
            let size = count.size()
            count.draw(at: NSPoint(x: right - size.width, y: middle - size.height / 2))
            middle -= rowHeight
        }
    }

    private func drawStatus(_ status: String) {
        let style = NSMutableParagraphStyle()
        style.alignment = .center
        let text = NSAttributedString(
            string: status,
            attributes: [
                .font: signFont(size: 20, weight: .medium),
                .foregroundColor: Palette.paper,
                .paragraphStyle: style,
            ])
        let box = bounds.insetBy(dx: 16, dy: 0)
        let height = text.boundingRect(
            with: NSSize(width: box.width, height: .greatestFiniteMagnitude),
            options: [.usesLineFragmentOrigin]
        ).height
        let line = NSRect(
            x: box.minX, y: bounds.midY - height / 2, width: box.width, height: height)
        text.draw(with: line, options: [.usesLineFragmentOrigin])
    }
}
