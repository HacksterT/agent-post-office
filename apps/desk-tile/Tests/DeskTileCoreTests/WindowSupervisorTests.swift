import Foundation
import Testing

@testable import DeskTileCore

/// A child the test drives by hand.
@MainActor
final class FakeChild: WindowChild {
    let handlers: WindowChildHandlers
    var terminations = 0

    init(_ handlers: WindowChildHandlers) {
        self.handlers = handlers
    }

    func terminate() { terminations += 1 }
    func waitUntilGone(timeout: Double) -> Bool { true }

    func out(_ line: String) { handlers.stdoutLine(line) }
    func err(_ line: String) { handlers.stderrLine(line) }
    func end(_ end: ChildEnd) { handlers.ended(end) }
}

/// Records every launch and when it happened on the fake clock.
@MainActor
final class FakeLauncher: WindowLauncher {
    let clock: FakeClock
    var children: [FakeChild] = []
    var launchTimes: [Double] = []

    init(clock: FakeClock) {
        self.clock = clock
    }

    func launch(_ handlers: WindowChildHandlers) -> WindowChild {
        let child = FakeChild(handlers)
        children.append(child)
        launchTimes.append(clock.now)
        return child
    }

    var latest: FakeChild { children.last! }
}

@MainActor
final class SupervisorHarness {
    nonisolated static let link = "Post office window: http://127.0.0.1:7312/?key=Sekret_key-1\n"
    nonisolated static let keyed = URL(string: "http://127.0.0.1:7312/?key=Sekret_key-1")!
    nonisolated static let ready =
        "INFO:     Uvicorn running on http://127.0.0.1:7312 (Press CTRL+C to quit)\n"
    nonisolated static let portInUse =
        "ERROR:    [Errno 48] error while attempting to bind on address ('127.0.0.1', 7312): "
        + "[errno 48] address already in use\n"
    nonisolated static let noStore =
        "No post office store at /h/PostOffice. Run postoffice serve or postoffice admin first.\n"

    let clock = FakeClock()
    let launcher: FakeLauncher
    var states: [WindowSupervisor.State] = []
    private(set) var supervisor: WindowSupervisor!

    init() {
        launcher = FakeLauncher(clock: clock)
        supervisor = WindowSupervisor(
            launcher: launcher, scheduler: clock,
            onChange: { [unowned self] state in self.states.append(state) })
        supervisor.start()
    }

    var state: WindowSupervisor.State { supervisor.state }

    /// Every click target the supervisor has had, the current one included.
    var targets: [URL?] { ([.starting] + states).map(\.clickTarget) }

    func serve() {
        launcher.latest.out(Self.link)
        launcher.latest.err(Self.ready)
    }
}

@MainActor
@Suite struct WindowSupervisorTests {
    @Test func itStartsOneChildAndIsStarting() {
        let h = SupervisorHarness()
        #expect(h.launcher.children.count == 1)
        #expect(h.state == .starting)
        #expect(h.state.clickTarget == nil)
        #expect(h.state.footer == nil)
    }

    @Test func servingNeedsTheLinkThenTheReadyLine() {
        let h = SupervisorHarness()
        h.launcher.latest.out(SupervisorHarness.link)
        #expect(h.state == .starting)
        #expect(h.state.clickTarget == nil)
        h.launcher.latest.err(SupervisorHarness.ready)
        #expect(h.state == .serving(SupervisorHarness.keyed))
        #expect(h.state.clickTarget == SupervisorHarness.keyed)
        #expect(h.state.footer == nil)
    }

    @Test func servingNeedsTheReadyLineThenTheLink() {
        let h = SupervisorHarness()
        h.launcher.latest.err("INFO:     Started server process [1]\n")
        h.launcher.latest.err(SupervisorHarness.ready)
        #expect(h.state == .starting)
        h.launcher.latest.out(SupervisorHarness.link)
        #expect(h.state == .serving(SupervisorHarness.keyed))
    }

    @Test func anExitAfterTheLinkButBeforeReadyGivesNoClickTarget() {
        let h = SupervisorHarness()
        h.launcher.latest.out(SupervisorHarness.link)
        h.launcher.latest.err("Traceback (most recent call last):\n")
        h.launcher.latest.end(.exited(1))
        #expect(h.state == .stopped)
        #expect(h.state.clickTarget == nil)
        #expect(!h.targets.contains(SupervisorHarness.keyed))
    }

    @Test func portInUseGivesElsewhereAndTheUnkeyedLinkNeverTheKeyedOne() {
        let h = SupervisorHarness()
        h.launcher.latest.out(SupervisorHarness.link)
        #expect(h.state.clickTarget == nil)
        h.launcher.latest.err(SupervisorHarness.portInUse)
        #expect(h.state.clickTarget == nil)
        h.launcher.latest.end(.exited(3))
        #expect(h.state == .elsewhere)
        #expect(h.state.clickTarget == URL(string: "http://127.0.0.1:7312/"))
        #expect(h.state.footer == "Window running elsewhere")
        #expect(!h.targets.contains(SupervisorHarness.keyed))
    }

    @Test func elsewhereKeepsRetryingAndTakesThePortBack() {
        let h = SupervisorHarness()
        h.launcher.latest.out(SupervisorHarness.link)
        h.launcher.latest.err(SupervisorHarness.portInUse)
        h.launcher.latest.end(.exited(3))
        h.clock.advance(to: 1)
        #expect(h.launcher.children.count == 2)
        #expect(h.state == .elsewhere)
        h.serve()
        #expect(h.state == .serving(SupervisorHarness.keyed))
        #expect(h.state.footer == nil)
    }

    @Test func noStoreGivesStoppedAndRestartsBackOffTo60() {
        let h = SupervisorHarness()
        var ends: [Double] = []
        for _ in 0..<9 {
            h.launcher.latest.err(SupervisorHarness.noStore)
            h.launcher.latest.end(.exited(1))
            #expect(h.state == .stopped)
            #expect(h.state.footer == "Window stopped")
            #expect(h.state.clickTarget == nil)
            ends.append(h.clock.now)
            let launched = h.launcher.children.count
            h.clock.advance(to: h.clock.now + 59.999)
            if h.launcher.children.count == launched { h.clock.advance(to: h.clock.now + 0.001) }
            #expect(h.launcher.children.count == launched + 1)
        }
        let delays = zip(ends, h.launcher.launchTimes.dropFirst()).map { $1 - $0 }
        #expect(delays == [1, 2, 4, 8, 16, 32, 60, 60, 60])
        // The state never went back to starting during the restarts.
        #expect(h.states == [.stopped])
    }

    @Test func theBackoffResetsAfterServing() {
        let h = SupervisorHarness()
        for _ in 0..<4 {
            h.launcher.latest.end(.exited(1))
            h.clock.advance(to: h.clock.now + 60)
        }
        #expect(h.launcher.children.count == 5)
        h.serve()
        let served = h.clock.now
        h.launcher.latest.end(.exited(1))
        h.clock.advance(to: served + 0.999)
        #expect(h.launcher.children.count == 5)
        h.clock.advance(to: served + 1)
        #expect(h.launcher.children.count == 6)
    }

    @Test func killingAServingChildGivesStoppedAndARestartAfterOneSecond() {
        let h = SupervisorHarness()
        h.serve()
        h.clock.advance(to: 100)
        h.launcher.latest.end(.signalled(9))
        #expect(h.state == .stopped)
        #expect(h.state.footer == "Window stopped")
        #expect(h.state.clickTarget == nil)
        h.clock.advance(to: 100.999)
        #expect(h.launcher.children.count == 1)
        h.clock.advance(to: 101)
        #expect(h.launcher.children.count == 2)
        #expect(h.launcher.launchTimes.last == 101)
        #expect(h.state == .stopped)
        h.serve()
        #expect(h.state == .serving(SupervisorHarness.keyed))
    }

    @Test(arguments: [
        "junk\n",
        "INFO:     Started server process [1]\n",
        "Post office window: http://10.0.0.1:7312/?key=abc\n",
    ])
    func aBadFirstLineTerminatesTheChild(_ line: String) {
        let h = SupervisorHarness()
        let first = h.launcher.latest
        first.out(line)
        #expect(first.terminations == 1)
        #expect(h.state == .stopped)
        // Its later lines and its end change nothing.
        first.out(SupervisorHarness.link)
        first.err(SupervisorHarness.ready)
        first.end(.signalled(15))
        #expect(h.state == .stopped)
        #expect(h.states == [.stopped])
        h.clock.advance(to: 1)
        #expect(h.launcher.children.count == 2)
        h.clock.advance(to: 100)
        #expect(h.launcher.children.count == 2)
    }

    @Test func onlyTheFirstStdoutLineCounts() {
        let h = SupervisorHarness()
        h.launcher.latest.out(SupervisorHarness.link)
        h.launcher.latest.out("junk\n")
        h.launcher.latest.err(SupervisorHarness.ready)
        #expect(h.state == .serving(SupervisorHarness.keyed))
        #expect(h.launcher.latest.terminations == 0)
    }

    @Test func stopTerminatesTheChildAndSchedulesNothingMore() {
        let h = SupervisorHarness()
        h.serve()
        let child = h.launcher.latest
        h.supervisor.stop()
        #expect(child.terminations == 1)
        child.end(.signalled(15))
        h.clock.advance(to: 3600)
        #expect(h.launcher.children.count == 1)
        #expect(child.terminations == 1)
        #expect(h.supervisor.waitUntilChildGone(timeout: 1))
        h.supervisor.start()
        #expect(h.launcher.children.count == 1)
    }

    @Test func stopCancelsAPendingRestart() {
        let h = SupervisorHarness()
        h.launcher.latest.end(.exited(1))
        h.supervisor.stop()
        h.clock.advance(to: 3600)
        #expect(h.launcher.children.count == 1)
        #expect(h.launcher.latest.terminations == 0)
    }

    @Test func callbacksFromAStaleChildAreIgnored() {
        let h = SupervisorHarness()
        let stale = h.launcher.latest
        stale.end(.exited(1))
        h.clock.advance(to: 1)
        let current = h.launcher.latest
        #expect(current !== stale)
        stale.out(SupervisorHarness.link)
        stale.err(SupervisorHarness.ready)
        #expect(h.state == .stopped)
        stale.err(SupervisorHarness.portInUse)
        stale.end(.exited(3))
        #expect(h.state == .stopped)
        h.clock.advance(to: 3600)
        #expect(h.launcher.children.count == 2)
        current.out(SupervisorHarness.link)
        current.err(SupervisorHarness.ready)
        #expect(h.state == .serving(SupervisorHarness.keyed))
    }
}

@Suite struct RestartBackoffTests {
    @Test func theDelaysDoubleFromOneToSixty() {
        var backoff = RestartBackoff()
        let delays = (0..<9).map { _ in backoff.nextDelay() }
        #expect(delays == [1, 2, 4, 8, 16, 32, 60, 60, 60])
    }

    @Test func resetGoesBackToOne() {
        var backoff = RestartBackoff()
        for _ in 0..<5 { _ = backoff.nextDelay() }
        backoff.reset()
        #expect(backoff.nextDelay() == 1)
        #expect(backoff.nextDelay() == 2)
    }
}

@Suite struct WindowExitTests {
    @Test func addressAlreadyInUseIsPortInUse() {
        let lines = [
            "Post office window: http://127.0.0.1:7312/?key=k\n",
            SupervisorHarness.portInUse,
        ]
        #expect(WindowExit(.exited(3), stderrLines: lines) == .portInUse)
    }

    @Test func theNoStoreLineIsNoStore() {
        #expect(WindowExit(.exited(1), stderrLines: [SupervisorHarness.noStore]) == .noStore)
    }

    @Test func theNoStoreTextMustStartTheLine() {
        let line = "postoffice: No post office store at /h\n"
        #expect(WindowExit(.exited(1), stderrLines: [line]) == .other)
    }

    @Test(arguments: [
        ChildEnd.exited(0), .exited(1), .exited(3), .signalled(9), .signalled(15), .failedToStart,
    ])
    func anythingElseIsOther(_ end: ChildEnd) {
        #expect(WindowExit(end, stderrLines: ["Traceback\n", SupervisorHarness.ready]) == .other)
    }

    @Test func anEndByASignalIsOtherWhateverStderrSaid() {
        #expect(WindowExit(.signalled(15), stderrLines: [SupervisorHarness.portInUse]) == .other)
        #expect(WindowExit(.signalled(15), stderrLines: [SupervisorHarness.noStore]) == .other)
    }
}
