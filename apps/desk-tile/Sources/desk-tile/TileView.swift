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

/// Draws the tile: wood with a brass edge and the quit × in its top-right
/// corner, then the rows or one status text, then a brass rule and a row per
/// agent box (full rows, then short dim collapsed ones), and the window footer
/// when there is one, all at `layout`'s metrics. Before the first
/// glance answer `state` is nil and only the empty tile, the × (and any footer)
/// show. A press that stays within the click slop calls `onQuit` when it went
/// down and came up on the ×, `onClick` when it went down off the ×; one that
/// goes further drags the window from anywhere and then calls `onDragged`.
final class TileView: NSView {
    static let cornerRadius: CGFloat = 18
    static let edge: CGFloat = 3

    var state: DisplayState? {
        didSet {
            needsDisplay = true
            setAccessibilityValue(DisplayState.accessibilityValue(state: state, footer: footer))
        }
    }

    var footer: String? {
        didSet {
            needsDisplay = true
            setAccessibilityValue(DisplayState.accessibilityValue(state: state, footer: footer))
        }
    }

    var layout = TileLayout(fullRows: 0, collapsedRows: 0, widestLabel: 0) {
        didSet { needsDisplay = true }
    }

    var onClick: (() -> Void)?
    var onQuit: (() -> Void)?
    var onDragged: (() -> Void)?

    private var press: ClickGesture?
    private var pressOrigin = NSPoint.zero
    private var pressOnQuit = false
    private lazy var quitElement = QuitAccessibilityElement(tile: self)

    // The view moves the window itself, so a press can be told from a drag.
    override var mouseDownCanMoveWindow: Bool { false }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    override func mouseDown(with event: NSEvent) {
        press = ClickGesture(down: NSEvent.mouseLocation)
        pressOrigin = window?.frame.origin ?? .zero
        pressOnQuit = isOnQuit(event)
    }

    override func mouseDragged(with event: NSEvent) {
        guard var press, let window else { return }
        let mouse = NSEvent.mouseLocation
        press.moved(to: mouse)
        self.press = press
        guard !press.isClick else { return }
        window.setFrameOrigin(
            NSPoint(
                x: pressOrigin.x + mouse.x - press.down.x,
                y: pressOrigin.y + mouse.y - press.down.y))
    }

    override func mouseUp(with event: NSEvent) {
        guard var press else { return }
        self.press = nil
        press.moved(to: NSEvent.mouseLocation)
        if !press.isClick { onDragged?() }
        let outcome = PressOutcome(
            downOnQuit: pressOnQuit, upOnQuit: isOnQuit(event), isClick: press.isClick)
        switch outcome {
        case .quit: onQuit?()
        case .open: onClick?()
        case .nothing: break
        }
    }

    private func isOnQuit(_ event: NSEvent) -> Bool {
        QuitButton.contains(convert(event.locationInWindow, from: nil), in: bounds)
    }

    // VoiceOver reads the tile as one button: a fixed label, the state and footer
    // as its value. A press does what a click does. The × is its own button.
    override func isAccessibilityElement() -> Bool { true }

    override func accessibilityRole() -> NSAccessibility.Role? { .button }

    override func accessibilityLabel() -> String? { "Post office" }

    override func accessibilityPerformPress() -> Bool {
        onClick?()
        return true
    }

    override func accessibilityChildren() -> [Any]? { [quitElement] }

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

        drawQuit()
        if let footer { drawFooter(footer) }
        guard let state else { return }
        if case .rows(let rows, _) = state {
            drawRows(rows, middles: rows.indices.map(layout.rowMidY))
        } else if let status = state.status {
            drawStatus(status)
        }
        drawRule()
        let boxes = state.boxRows
        drawRows(boxes, middles: boxes.indices.map(layout.boxRowMidY))
    }

    /// The width of the widest box label, each in the font its row is drawn in.
    static func widestLabel(_ rows: [DisplayRow]) -> CGFloat {
        let full = signFont(size: TileLayout.compactLabelFontSize, weight: .medium)
        let collapsed = signFont(size: TileLayout.collapsedLabelFontSize, weight: .medium)
        let widths = rows.map {
            NSAttributedString(
                string: $0.label, attributes: [.font: $0.collapsed ? collapsed : full]
            ).size().width
        }
        return widths.max() ?? 0
    }

    /// The 1-point brass rule between the summary rows and the box rows, inset
    /// to the row margins; none with no box rows.
    private func drawRule() {
        guard let middle = layout.ruleMidY else { return }
        let thickness = TileLayout.ruleThickness
        Palette.brass.setFill()
        NSRect(
            x: layout.ruleMinX, y: middle - thickness / 2,
            width: layout.ruleMaxX - layout.ruleMinX, height: thickness
        ).fill()
    }

    /// The × glyph centred in its hit rectangle.
    private func drawQuit() {
        let mark = NSAttributedString(
            string: "\u{00D7}",
            attributes: [
                .font: signFont(size: 14, weight: .medium),
                .foregroundColor: Palette.brass,
            ])
        let size = mark.size()
        let rect = QuitButton.rect(in: bounds)
        mark.draw(at: NSPoint(x: rect.midX - size.width / 2, y: rect.midY - size.height / 2))
    }

    /// One centred line inside the brass edge, below the lowest row.
    private func drawFooter(_ footer: String) {
        let style = NSMutableParagraphStyle()
        style.alignment = .center
        style.lineBreakMode = .byTruncatingTail
        let text = NSAttributedString(
            string: footer,
            attributes: [
                .font: signFont(size: 13, weight: .regular),
                .foregroundColor: Palette.brass,
                .paragraphStyle: style,
            ])
        let height = text.size().height
        text.draw(
            with: NSRect(x: 12, y: 9, width: bounds.width - 24, height: height),
            options: [.usesLineFragmentOrigin, .truncatesLastVisibleLine])
    }

    /// Draws each row at its vertical middle: the light, the label (truncated
    /// at the tail when too wide) and the count at the right. A collapsed row
    /// is its label alone, smaller and dimmed.
    private func drawRows(_ rows: [DisplayRow], middles: [CGFloat]) {
        let labelFont = signFont(size: layout.labelFontSize, weight: .medium)
        let collapsedFont = signFont(size: TileLayout.collapsedLabelFontSize, weight: .medium)
        let countFont = signFont(size: layout.countFontSize, weight: .medium)
        let left = TileLayout.lightX
        let right = bounds.maxX - TileLayout.rightInset
        let style = NSMutableParagraphStyle()
        style.lineBreakMode = .byTruncatingTail
        for (row, middle) in zip(rows, middles) {
            if row.collapsed {
                let label = NSAttributedString(
                    string: row.label,
                    attributes: [
                        .font: collapsedFont,
                        .foregroundColor: Palette.brass.withAlphaComponent(0.55),
                        .paragraphStyle: style,
                    ])
                let labelHeight = label.size().height
                label.draw(
                    with: NSRect(
                        x: TileLayout.labelX, y: middle - labelHeight / 2,
                        width: layout.labelMaxWidth, height: labelHeight),
                    options: [.usesLineFragmentOrigin, .truncatesLastVisibleLine])
                continue
            }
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
                attributes: [
                    .font: labelFont, .foregroundColor: Palette.brass, .paragraphStyle: style,
                ])
            let labelHeight = label.size().height
            label.draw(
                with: NSRect(
                    x: TileLayout.labelX, y: middle - labelHeight / 2,
                    width: layout.labelMaxWidth, height: labelHeight),
                options: [.usesLineFragmentOrigin, .truncatesLastVisibleLine])
            let count = NSAttributedString(
                string: row.count,
                attributes: [.font: countFont, .foregroundColor: Palette.paper])
            let size = count.size()
            count.draw(at: NSPoint(x: right - size.width, y: middle - size.height / 2))
        }
    }

    private func drawStatus(_ status: String) {
        let style = NSMutableParagraphStyle()
        style.alignment = .center
        let text = NSAttributedString(
            string: status,
            attributes: [
                .font: signFont(size: layout.statusFontSize, weight: .medium),
                .foregroundColor: Palette.paper,
                .paragraphStyle: style,
            ])
        let box = bounds.insetBy(dx: 16, dy: 0)
        let height = text.boundingRect(
            with: NSSize(width: box.width, height: .greatestFiniteMagnitude),
            options: [.usesLineFragmentOrigin]
        ).height
        let line = NSRect(
            x: box.minX, y: layout.statusMidY - height / 2, width: box.width, height: height)
        text.draw(with: line, options: [.usesLineFragmentOrigin])
    }
}

/// The × as VoiceOver sees it: a child button of the tile, labelled
/// `Quit desk tile`, over the hit rectangle; a press quits as a click does.
final class QuitAccessibilityElement: NSAccessibilityElement {
    private weak var tile: TileView?

    init(tile: TileView) {
        self.tile = tile
        super.init()
        setAccessibilityParent(tile)
    }

    override func isAccessibilityElement() -> Bool { true }

    override func accessibilityRole() -> NSAccessibility.Role? { .button }

    override func accessibilityLabel() -> String? { "Quit desk tile" }

    // AppKit asks for accessibility on the main thread.
    override func accessibilityFrame() -> NSRect {
        guard let tile else { return .zero }
        return MainActor.assumeIsolated {
            NSAccessibility.screenRect(fromView: tile, rect: QuitButton.rect(in: tile.bounds))
        }
    }

    override func accessibilityPerformPress() -> Bool {
        guard let tile else { return false }
        MainActor.assumeIsolated { tile.onQuit?() }
        return true
    }
}
