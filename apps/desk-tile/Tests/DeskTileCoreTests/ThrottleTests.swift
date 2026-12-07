import Testing

@testable import DeskTileCore

/// A fake monotonic clock whose one-shot delays fire only when advanced.
@MainActor
final class FakeClock: OneShotScheduler {
    var now = 0.0
    private var queue: [(at: Double, order: Int, action: @MainActor () -> Void)] = []
    private var order = 0

    func after(_ seconds: Double, _ action: @escaping @MainActor () -> Void) {
        queue.append((now + seconds, order, action))
        order += 1
    }

    func advance(to time: Double) {
        while let next = queue.indices.min(by: {
            (queue[$0].at, queue[$0].order) < (queue[$1].at, queue[$1].order)
        }), queue[next].at <= time {
            let due = queue.remove(at: next)
            now = due.at
            due.action()
        }
        now = time
    }
}

/// A throttle over the fake clock that records when glance starts. With
/// `holding` set, a run stays in progress until `finishRun` is called.
@MainActor
final class Harness {
    static let home = "/h/PostOffice"
    let clock = FakeClock()
    var starts: [Double] = []
    var outcomes: [GlanceOutcome] = []
    var holding = false
    private var running: (@MainActor (GlanceOutcome) -> Void)?
    private(set) var throttle: RefreshThrottle!

    init() {
        throttle = RefreshThrottle(
            scheduler: clock,
            run: { [unowned self] done in
                self.starts.append(self.clock.now)
                if self.holding {
                    self.running = done
                } else {
                    done(.counts(Counts(inLine: 1, flagged: 0, toSign: 0)))
                }
            },
            onOutcome: { [unowned self] outcome in self.outcomes.append(outcome) })
    }

    func change(_ name: String) {
        let path = "\(Self.home)/\(name)"
        if isRelevantChange(path: path, dataHome: Self.home) { throttle.relevantChange() }
    }

    func finishRun() {
        let done = running
        running = nil
        done?(.noStore)
    }
}

@MainActor
@Suite struct ThrottleTests {
    @Test func aBurstInsideOneSecondRunsGlanceOnceOneSecondAfterTheFirst() {
        let h = Harness()
        for i in 0..<50 {
            h.clock.advance(to: Double(i) * 0.019)
            h.change(i.isMultiple(of: 2) ? "postoffice.db-wal" : "postoffice.db")
        }
        h.clock.advance(to: 0.999)
        #expect(h.starts.isEmpty)
        h.clock.advance(to: 10)
        #expect(h.starts == [1.0])
        #expect(h.outcomes.count == 1)
    }

    @Test func changesSpreadOverThreeSecondsRunAtMostOncePerSecond() {
        let h = Harness()
        for i in 0...30 {
            h.clock.advance(to: Double(i) * 0.1)
            h.change("postoffice.db-wal")
        }
        h.clock.advance(to: 10)
        #expect(!h.starts.isEmpty)
        #expect(h.starts.count <= 4)
        for (earlier, later) in zip(h.starts, h.starts.dropFirst()) {
            #expect(later - earlier >= 1)
        }
        // The last change is picked up within about 2 seconds.
        #expect(h.starts.last! >= 3.0 && h.starts.last! <= 5.0)
    }

    @Test func aChangeDuringARunGetsOneMoreRunAfterIt() {
        let h = Harness()
        h.holding = true
        h.change("postoffice.db")
        h.clock.advance(to: 1)
        #expect(h.starts == [1])
        h.clock.advance(to: 1.2)
        h.change("postoffice.db-wal")
        h.change("postoffice.db")
        h.clock.advance(to: 1.5)
        #expect(h.starts == [1])
        h.finishRun()
        h.clock.advance(to: 1.99)
        #expect(h.starts == [1])
        h.clock.advance(to: 2)
        #expect(h.starts == [1, 2])
        h.finishRun()
        h.clock.advance(to: 100)
        #expect(h.starts == [1, 2])
    }

    @Test func aRunLongerThanASecondIsFollowedAtOnce() {
        let h = Harness()
        h.holding = true
        h.change("postoffice.db")
        h.clock.advance(to: 1)
        h.clock.advance(to: 1.5)
        h.change("postoffice.db")
        h.clock.advance(to: 3)
        h.finishRun()
        h.clock.advance(to: 3)
        #expect(h.starts == [1, 3])
    }

    @Test func launchRunsAtOnce() {
        let h = Harness()
        h.throttle.refreshNow()
        #expect(h.starts == [0])
    }

    @Test func wakeRunsAtOnceAndCoversAPendingChange() {
        let h = Harness()
        h.throttle.refreshNow()
        h.clock.advance(to: 500)
        h.change("postoffice.db")
        h.clock.advance(to: 500.5)
        h.throttle.refreshNow()
        #expect(h.starts == [0, 500.5])
        h.clock.advance(to: 600)
        #expect(h.starts == [0, 500.5])
    }

    @Test func wakeDuringARunRunsRightAfterIt() {
        let h = Harness()
        h.holding = true
        h.throttle.refreshNow()
        h.clock.advance(to: 0.2)
        h.throttle.refreshNow()
        #expect(h.starts == [0])
        h.clock.advance(to: 0.4)
        h.finishRun()
        #expect(h.starts == [0, 0.4])
    }

    @Test func idleAfterLaunchRunsNothingInAnHour() {
        let h = Harness()
        h.throttle.refreshNow()
        h.clock.advance(to: 3600)
        #expect(h.starts == [0])
    }

    @Test(arguments: ["postoffice.db-shm", "blobs/x", "postal-rules.md"])
    func otherFilesRunNothing(_ name: String) {
        let h = Harness()
        for i in 0..<20 {
            h.clock.advance(to: Double(i) * 0.5)
            h.change(name)
        }
        h.clock.advance(to: 3600)
        #expect(h.starts.isEmpty)
    }

    @Test(arguments: ["postoffice.db", "postoffice.db-wal"])
    func theStoreAndItsLogRunGlance(_ name: String) {
        let h = Harness()
        h.change(name)
        h.clock.advance(to: 3600)
        #expect(h.starts == [1])
    }
}
