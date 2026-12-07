import Foundation

/// The delays before each restart of the window: 1 second doubling to 60.
public struct RestartBackoff: Equatable, Sendable {
    public static let first: Double = 1
    public static let longest: Double = 60

    private var upcoming = first

    public init() {}

    public mutating func nextDelay() -> Double {
        let delay = upcoming
        upcoming = min(upcoming * 2, Self.longest)
        return delay
    }

    public mutating func reset() {
        upcoming = Self.first
    }
}

/// How a window child ended.
public enum ChildEnd: Equatable, Sendable {
    case exited(Int32)
    case signalled(Int32)
    case failedToStart
}

/// What the window's stderr has said so far. Only these marks are kept,
/// never the text.
public struct StderrSigns: Equatable, Sendable {
    public private(set) var ready = false
    public private(set) var portInUse = false
    public private(set) var noStore = false

    public init() {}

    public mutating func note(_ line: String) {
        if line.contains("Uvicorn running on") { ready = true }
        if line.contains("address already in use") { portInUse = true }
        if line.hasPrefix("No post office store at") { noStore = true }
    }
}

/// Why a window child is gone.
public enum WindowExit: Equatable, Sendable {
    case portInUse
    case noStore
    case other

    /// An exit whose stderr said `address already in use` is `portInUse`, one
    /// with a line starting `No post office store at` is `noStore`; anything
    /// else, an end by a signal or a failed start included, is `other`.
    public init(_ end: ChildEnd, signs: StderrSigns) {
        guard case .exited = end else {
            self = .other
            return
        }
        if signs.portInUse {
            self = .portInUse
        } else if signs.noStore {
            self = .noStore
        } else {
            self = .other
        }
    }

    public init(_ end: ChildEnd, stderrLines: [String]) {
        var signs = StderrSigns()
        for line in stderrLines { signs.note(line) }
        self.init(end, signs: signs)
    }
}

/// What a running window child reports, each on the main actor, in order:
/// stdout and stderr lines as they come, then its end once.
public struct WindowChildHandlers: Sendable {
    public let stdoutLine: @MainActor @Sendable (String) -> Void
    public let stderrLine: @MainActor @Sendable (String) -> Void
    public let ended: @MainActor @Sendable (ChildEnd) -> Void

    public init(
        stdoutLine: @escaping @MainActor @Sendable (String) -> Void,
        stderrLine: @escaping @MainActor @Sendable (String) -> Void,
        ended: @escaping @MainActor @Sendable (ChildEnd) -> Void
    ) {
        self.stdoutLine = stdoutLine
        self.stderrLine = stderrLine
        self.ended = ended
    }
}

/// One `postoffice window` child.
@MainActor
public protocol WindowChild: AnyObject {
    /// Asks the child to end; it reports its end through its handlers.
    func terminate()
    /// Blocks until the child is gone or the time is up; true when it is gone.
    func waitUntilGone(timeout: Double) -> Bool
}

/// Starts window children. A launcher never calls a handler before `launch`
/// returns.
@MainActor
public protocol WindowLauncher {
    func launch(_ handlers: WindowChildHandlers) -> WindowChild
}

/// Keeps one `postoffice window` child running and holds its launch link in
/// memory. A child is serving once it has printed its link and uvicorn has
/// said it is listening; the window prints the link before it binds, so a
/// child that lost the port never has its link used. A child that ends is
/// restarted after the next backoff delay.
@MainActor
public final class WindowSupervisor {
    public enum State: Equatable, Sendable {
        case starting
        case serving(URL)
        case stopped
        case elsewhere
    }

    public nonisolated static let elsewhereLink = URL(string: "http://127.0.0.1:7312/")!

    public private(set) var state: State = .starting {
        didSet { if state != oldValue { onChange(state) } }
    }

    private let launcher: WindowLauncher
    private let scheduler: OneShotScheduler
    private let onChange: @MainActor (State) -> Void
    private var backoff = RestartBackoff()
    private var child: WindowChild?
    private var stoppedChild: WindowChild?
    private var generation = 0
    private var pendingRestart: Int?
    private var halted = false
    private var link: URL?
    private var sawFirstLine = false
    private var signs = StderrSigns()

    public init(
        launcher: WindowLauncher, scheduler: OneShotScheduler,
        onChange: @escaping @MainActor (State) -> Void
    ) {
        self.launcher = launcher
        self.scheduler = scheduler
        self.onChange = onChange
    }

    public func start() {
        guard !halted, child == nil else { return }
        launch()
    }

    /// Cancels any pending restart, terminates the child and starts no other.
    public func stop() {
        halted = true
        pendingRestart = nil
        // Later callbacks from the child no longer match the generation.
        generation += 1
        link = nil
        if let child {
            stoppedChild = child
            self.child = nil
            child.terminate()
        }
    }

    /// After `stop`, blocks until the stopped child is gone or the time is up.
    public func waitUntilChildGone(timeout: Double) -> Bool {
        stoppedChild?.waitUntilGone(timeout: timeout) ?? true
    }

    private func launch() {
        generation += 1
        let mine = generation
        link = nil
        sawFirstLine = false
        signs = StderrSigns()
        child = launcher.launch(
            WindowChildHandlers(
                stdoutLine: { [weak self] line in
                    guard let self, self.generation == mine else { return }
                    self.stdoutLine(line)
                },
                stderrLine: { [weak self] line in
                    guard let self, self.generation == mine else { return }
                    self.stderrLine(line)
                },
                ended: { [weak self] end in
                    guard let self, self.generation == mine else { return }
                    self.childEnded(WindowExit(end, signs: self.signs))
                }))
    }

    private func stdoutLine(_ line: String) {
        guard !sawFirstLine else { return }
        sawFirstLine = true
        if let parsed = WindowLink.parse(line) {
            link = parsed
            checkServing()
        } else {
            child?.terminate()
            childEnded(.other)
        }
    }

    private func stderrLine(_ line: String) {
        signs.note(line)
        checkServing()
    }

    private func checkServing() {
        guard let link, signs.ready else { return }
        state = .serving(link)
        backoff.reset()
    }

    private func childEnded(_ exit: WindowExit) {
        generation += 1
        child = nil
        link = nil
        state = exit == .portInUse ? .elsewhere : .stopped
        guard !halted else { return }
        let mine = generation
        pendingRestart = mine
        scheduler.after(backoff.nextDelay()) { [weak self] in
            guard let self, !self.halted, self.pendingRestart == mine else { return }
            self.pendingRestart = nil
            self.launch()
        }
    }
}

extension WindowSupervisor.State {
    /// What a click opens: the keyed link while serving, the unkeyed page
    /// when another window holds the port, else nothing.
    public var clickTarget: URL? {
        switch self {
        case .serving(let link): link
        case .elsewhere: WindowSupervisor.elsewhereLink
        case .starting, .stopped: nil
        }
    }

    /// The tile's footer line, or nil for none.
    public var footer: String? {
        switch self {
        case .stopped: "Window stopped"
        case .elsewhere: "Window running elsewhere"
        case .starting, .serving: nil
        }
    }
}
