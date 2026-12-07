/// How one attempt to start the data-home watcher ended.
public enum WatcherStart: Equatable, Sendable {
    /// The data home is missing or not a folder, so nothing was started.
    case dataHomeMissing
    case alreadyRunning
    case started
    case failed
}

/// Whether the latest watcher start attempt failed. A failure shows
/// `Can't read the post office` whatever glance reports, until a later
/// attempt (at launch or on wake) ends any other way.
public struct WatcherState: Equatable, Sendable {
    public private(set) var failed = false

    public init() {}

    public mutating func record(_ start: WatcherStart) {
        failed = start == .failed
    }

    /// What the tile draws for a glance outcome.
    public func display(_ outcome: GlanceOutcome) -> DisplayState {
        failed ? .failure : DisplayState(outcome)
    }
}
