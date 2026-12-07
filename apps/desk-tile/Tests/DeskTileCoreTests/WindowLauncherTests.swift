import Foundation
import Testing

@testable import DeskTileCore

/// Waits on the main actor, letting the launcher's callbacks run, until the
/// condition holds or the time is up.
@MainActor
func waitUntil(_ seconds: Double, _ condition: () -> Bool) async -> Bool {
    let deadline = Date().addingTimeInterval(seconds)
    while !condition() {
        if Date() > deadline { return false }
        try? await Task.sleep(nanoseconds: 20_000_000)
    }
    return true
}

/// What one real child handed over.
@MainActor
final class Recorder {
    var out: [String] = []
    var err: [String] = []
    var end: ChildEnd?

    var handlers: WindowChildHandlers {
        WindowChildHandlers(
            stdoutLine: { self.out.append($0) }, stderrLine: { self.err.append($0) },
            ended: { self.end = $0 })
    }
}

/// A supervisor over the real launcher and a fake clock that is never
/// advanced, so it starts one child only.
@MainActor
final class RealHarness {
    let supervisor: WindowSupervisor

    init(binary: String) {
        supervisor = WindowSupervisor(
            launcher: ProcessWindowLauncher(binary: binary), scheduler: FakeClock(),
            onChange: { _ in })
        supervisor.start()
    }

    var state: WindowSupervisor.State { supervisor.state }
}

@MainActor
@Suite struct WindowLauncherTests {
    static let key = "Rk3_-Zq9"
    static let link = "Post office window: http://127.0.0.1:6100/?key=\(key)"

    @Test func aWindowThatPrintsItsLinkAndIsReadyIsServing() async throws {
        let stub = try Stub(
            #"[ "$1" = window ] && [ $# -eq 1 ] || exit 9"# + "\n"
                + "echo '\(Self.link)'\n"
                + "echo 'INFO:     Uvicorn running on http://127.0.0.1:6100 "
                + "(Press CTRL+C to quit)' >&2\n"
                + "exec sleep 30")
        defer { stub.remove() }
        let h = RealHarness(binary: stub.path)
        let served = await waitUntil(10) { h.state != .starting }
        #expect(served)
        #expect(h.state == .serving(URL(string: "http://127.0.0.1:6100/?key=\(Self.key)")!))
        h.supervisor.stop()
        #expect(h.supervisor.waitUntilChildGone(timeout: 6))
    }

    @Test func aWindowThatLostThePortIsElsewhere() async throws {
        let stub = try Stub(
            "echo '\(Self.link)'\n"
                + "echo \"ERROR:    [Errno 48] error while attempting to bind on address "
                + "('127.0.0.1', 6100): [errno 48] address already in use\" >&2\n"
                + "exit 3")
        defer { stub.remove() }
        let h = RealHarness(binary: stub.path)
        let ended = await waitUntil(10) { h.state != .starting }
        #expect(ended)
        #expect(h.state == .elsewhere)
        #expect(h.state.clickTarget == URL(string: "http://127.0.0.1:7312/"))
        h.supervisor.stop()
    }

    @Test func aWindowWithNoStoreIsStopped() async throws {
        let stub = try Stub(
            "echo \"No post office store at $HOME/PostOffice. Run postoffice serve or "
                + "postoffice admin first.\" >&2\n"
                + "exit 1")
        defer { stub.remove() }
        let h = RealHarness(binary: stub.path)
        let ended = await waitUntil(10) { h.state != .starting }
        #expect(ended)
        #expect(h.state == .stopped)
        #expect(h.state.footer == "Window stopped")
        h.supervisor.stop()
    }

    @Test func aMissingBinaryIsStopped() async {
        let h = RealHarness(binary: "/nonexistent/desk-tile-test/postoffice")
        let ended = await waitUntil(10) { h.state != .starting }
        #expect(ended)
        #expect(h.state == .stopped)
        h.supervisor.stop()
    }

    @Test func terminateEndsASleepingChildWithinSixSeconds() async throws {
        let stub = try Stub("exec sleep 30")
        defer { stub.remove() }
        let r = Recorder()
        let child = ProcessWindowLauncher(binary: stub.path).launch(r.handlers)
        let started = Date()
        child.terminate()
        let ended = await waitUntil(6) { r.end != nil }
        #expect(ended)
        #expect(r.end == .signalled(SIGTERM))
        #expect(Date().timeIntervalSince(started) < 6)
        #expect(child.waitUntilGone(timeout: 0))
    }

    @Test func aChildThatIgnoresSIGTERMIsKilledWithinSixSeconds() async throws {
        let stub = try Stub("trap '' TERM\nexec sleep 30")
        defer { stub.remove() }
        let r = Recorder()
        let child = ProcessWindowLauncher(binary: stub.path).launch(r.handlers)
        // Let the shell set its trap before the signal.
        try await Task.sleep(nanoseconds: 300_000_000)
        let started = Date()
        child.terminate()
        #expect(child.waitUntilGone(timeout: 6))
        #expect(Date().timeIntervalSince(started) < 6)
        let ended = await waitUntil(2) { r.end != nil }
        #expect(ended)
        #expect(r.end == .signalled(SIGKILL))
    }

    @Test func linesAreCutAtTheLimitAndOnlyTheFirstStdoutLineIsHandedOver() async throws {
        let stub = try Stub(
            "head -c 10000 /dev/zero | tr '\\0' x\necho\necho second\necho err >&2\nexit 0")
        defer { stub.remove() }
        let r = Recorder()
        _ = ProcessWindowLauncher(binary: stub.path).launch(r.handlers)
        let ended = await waitUntil(10) { r.end != nil }
        #expect(ended)
        #expect(r.end == .exited(0))
        #expect(r.out.count == 1)
        #expect(r.out.first?.utf8.count == 4096)
        #expect(r.err == ["err\n"])
    }

    @Test func stderrAfterTheReadyLineIsDiscarded() async throws {
        let stub = try Stub(
            "echo 'INFO:     Uvicorn running on http://127.0.0.1:6100' >&2\n"
                + "echo later >&2\nexit 0")
        defer { stub.remove() }
        let r = Recorder()
        _ = ProcessWindowLauncher(binary: stub.path).launch(r.handlers)
        let ended = await waitUntil(10) { r.end != nil }
        #expect(ended)
        #expect(r.err == ["INFO:     Uvicorn running on http://127.0.0.1:6100\n"])
    }
}
