import Foundation

/// A clock and a one-shot delay. The throttle never repeats a delay: each one
/// is scheduled by an event, a finished run or nothing at all.
@MainActor
public protocol OneShotScheduler {
    /// Seconds on a monotonic clock.
    var now: Double { get }
    func after(_ seconds: Double, _ action: @escaping @MainActor () -> Void)
}

/// The main queue's one-shot delay and the system uptime clock.
public struct MainQueueScheduler: OneShotScheduler {
    public init() {}

    public var now: Double { Double(DispatchTime.now().uptimeNanoseconds) / 1_000_000_000 }

    public func after(_ seconds: Double, _ action: @escaping @MainActor () -> Void) {
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds) {
            MainActor.assumeIsolated { action() }
        }
    }
}

/// Decides when glance runs. A relevant change with nothing pending runs
/// glance 1 second later and later changes join that run. One run at a time:
/// a change during a run gets one more run after it, no sooner than 1 second
/// after the run before started. `refreshNow` (launch and wake) runs at once,
/// or right after a run in progress.
@MainActor
public final class RefreshThrottle {
    /// Starts one glance run and calls back once with its outcome.
    public typealias Run = (@escaping @MainActor (GlanceOutcome) -> Void) -> Void

    public static let interval: Double = 1

    private let scheduler: OneShotScheduler
    private let run: Run
    private let onOutcome: @MainActor (GlanceOutcome) -> Void
    private var running = false
    private var lastStart = 0.0
    private var pending: Int?
    private var generation = 0
    private var changedDuringRun = false
    private var nowAfterRun = false

    public init(
        scheduler: OneShotScheduler, run: @escaping Run,
        onOutcome: @escaping @MainActor (GlanceOutcome) -> Void
    ) {
        self.scheduler = scheduler
        self.run = run
        self.onOutcome = onOutcome
    }

    public func relevantChange() {
        if running {
            changedDuringRun = true
        } else if pending == nil {
            schedule(after: Self.interval)
        }
    }

    public func refreshNow() {
        if running {
            nowAfterRun = true
        } else {
            start()
        }
    }

    private func schedule(after seconds: Double) {
        generation += 1
        let mine = generation
        pending = mine
        scheduler.after(seconds) { [weak self] in
            guard let self, self.pending == mine else { return }
            self.start()
        }
    }

    private func start() {
        // A run now covers any change a pending run was for.
        pending = nil
        running = true
        lastStart = scheduler.now
        run { [weak self] outcome in self?.finish(outcome) }
    }

    private func finish(_ outcome: GlanceOutcome) {
        running = false
        onOutcome(outcome)
        if nowAfterRun {
            nowAfterRun = false
            changedDuringRun = false
            start()
        } else if changedDuringRun {
            changedDuringRun = false
            schedule(after: max(0, lastStart + Self.interval - scheduler.now))
        }
    }
}
