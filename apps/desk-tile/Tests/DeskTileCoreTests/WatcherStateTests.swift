import Testing

@testable import DeskTileCore

private let someCounts = GlanceOutcome.counts(Counts(inLine: 1, flagged: 0, toSign: 0))
private let zeroCounts = GlanceOutcome.counts(Counts(inLine: 0, flagged: 0, toSign: 0))

private func after(_ starts: WatcherStart...) -> WatcherState {
    var state = WatcherState()
    for start in starts { state.record(start) }
    return state
}

@Suite struct WatcherStateTests {
    @Test func beforeAnyAttemptAnOutcomeShowsAsItself() {
        let state = WatcherState()
        #expect(!state.failed)
        #expect(state.display(someCounts) == DisplayState(someCounts))
        #expect(state.display(.noStore) == .noStore)
        #expect(state.display(.failure) == .failure)
    }

    @Test func aFailedStartShowsFailureOverCountsAndASecondKeepsIt() {
        var state = after(.failed)
        #expect(state.failed)
        #expect(state.display(someCounts) == .failure)
        #expect(state.display(zeroCounts) == .failure)
        #expect(state.display(.noStore) == .failure)
        state.record(.failed)
        #expect(state.display(someCounts) == .failure)
    }

    @Test func aWakeThatFindsTheDataHomeMissingClearsAFailedStart() {
        let state = after(.failed, .dataHomeMissing)
        #expect(!state.failed)
        #expect(state.display(someCounts) == DisplayState(someCounts))
        #expect(state.display(someCounts) != .failure)
        #expect(state.display(zeroCounts) == .allClear(boxes: []))
        #expect(state.display(.noStore) == .noStore)
        #expect(state.display(.failure) == .failure)
    }

    @Test func aWakeThatStartsTheWatcherClearsAFailedStart() {
        let state = after(.failed, .started)
        #expect(state.display(someCounts) == DisplayState(someCounts))
        #expect(state.display(.noStore) == .noStore)
    }

    @Test func aWakeThatFindsTheWatcherRunningClearsAFailedStart() {
        let state = after(.failed, .alreadyRunning)
        #expect(state.display(someCounts) == DisplayState(someCounts))
        #expect(state.display(.noStore) == .noStore)
    }
}
