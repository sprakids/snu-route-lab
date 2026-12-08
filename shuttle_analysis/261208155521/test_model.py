from unittest import TestCase, main

from queue_inference import serve_route


def visit(t, on, off=0, free=20, kind="stop_tag", until=None):
    planned = (t, 44, free, 0, 0, 0)
    return (t, on, off, kind, t, t if until is None else until, planned, 44, 0)


class QueueTests(TestCase):
    def test_partial_zero_next_bus_fifo(self):
        # Same 12 eligible passengers, then 5 seats, no boardings, finally 7 seats.
        ready = list(range(12))
        events = [visit(60, 5), visit(120, 0, kind="bracketed_pass"), visit(180, 7)]
        rows, _, board, first = serve_route("line", ready, events, 5, False)
        self.assertEqual([r["queue_left"] for r in rows], [7, 7, 0])
        self.assertEqual(list(board.values()), [60] * 5 + [180] * 7)
        self.assertEqual(first, {i: 60 for i in range(5, 12)})
        self.assertEqual(rows[0]["capacity_support"], "baseline_has_spare_space")
        self.assertEqual(sum(r["board"] for r in rows), 12)
        _, _, open_board, _ = serve_route("line", ready, events, 5, True)
        self.assertEqual(list(open_board.values()), [60] * 12)

    def test_simultaneous_pair_serves_one_queue(self):
        rows, _, _, first = serve_route(
            "line", [0] * 12, [visit(60, 5), visit(60, 4), visit(180, 3)], 5, False
        )
        self.assertEqual([r["queue_left"] for r in rows], [3, 0])
        self.assertEqual(len(first), 3)

    def test_single_remaining_passenger_is_counted(self):
        rows, _, _, first = serve_route(
            "line", [0, 5], [visit(60, 1, free=1), visit(120, 1)], 5, False
        )
        self.assertFalse(rows[0]["large_queue"])
        self.assertEqual(
            rows[0]["capacity_support"], "consistent_with_simulated_full_load"
        )
        self.assertEqual(len(first), 1)

    def test_alighting_or_an_open_door_is_not_a_full_pass(self):
        rows, _, _, first = serve_route(
            "line",
            [0, 0],
            [visit(60, 0, off=1), visit(120, 1, until=180), visit(180, 1)],
            5,
            False,
        )
        self.assertEqual(
            [r["interpretation"] for r in rows[:2]],
            ["zero_boarding_after_alighting", "boarding_in_progress"],
        )
        self.assertFalse(first)

    def test_missing_card_event_is_distinguishable_from_observed_zero(self):
        rows, _, _, _ = serve_route(
            "line",
            [0],
            [visit(60, None, kind="schedule_only"), visit(120, 1)],
            5,
            False,
        )
        self.assertIsNone(rows[0]["card_board"])
        self.assertEqual(rows[0]["interpretation"], "simulated_zero_possible_full")
        self.assertEqual(rows[0]["queue_left"], 1)

    def test_empty_queue(self):
        rows, _, _, first = serve_route(
            "line", [90], [visit(60, 0, kind="bracketed_pass"), visit(120, 1)], 5, False
        )
        self.assertEqual(rows[0]["interpretation"], "no_eligible_queue")
        self.assertFalse(first)


if __name__ == "__main__":
    main()
