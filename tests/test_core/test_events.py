import threading
import unittest
from dataclasses import FrozenInstanceError

from minigalaxy.core.events import Error, Event, EventBus, LibraryUpdated


class TestEventModels(unittest.TestCase):
    def test_events_are_immutable(self):
        event = Error("failed", detail="why")
        with self.assertRaises(FrozenInstanceError):
            event.message = "changed"
        with self.assertRaises(FrozenInstanceError):
            event.occurred_at = 0

    def test_events_have_independent_timestamps(self):
        first = LibraryUpdated()
        second = LibraryUpdated()
        self.assertIsInstance(first, Event)
        self.assertLessEqual(first.occurred_at, second.occurred_at)


class TestEventBus(unittest.TestCase):
    def setUp(self):
        self.bus = EventBus()

    def tearDown(self):
        self.bus.close()

    def test_subscribe_publish_unsubscribe(self):
        received = []
        subscription = self.bus.subscribe(LibraryUpdated, received.append)
        self.bus.publish(LibraryUpdated((1, 2)))
        self.assertTrue(self.bus.wait_for_idle())
        self.assertEqual([(1, 2)], [event.game_ids for event in received])

        self.assertTrue(self.bus.unsubscribe(subscription))
        self.bus.publish(LibraryUpdated((3,)))
        self.bus.wait_for_idle()
        self.assertEqual(1, len(received))
        self.assertFalse(self.bus.unsubscribe(subscription))

    def test_base_event_subscriber_sees_all_events(self):
        seen = []
        self.bus.subscribe(Event, seen.append)
        self.bus.publish(Error("boom"))
        self.bus.publish(LibraryUpdated())
        self.bus.wait_for_idle()
        self.assertEqual(["Error", "LibraryUpdated"], [type(e).__name__ for e in seen])

    def test_threaded_publish_does_not_block_or_lose_events(self):
        received = []
        self.bus.subscribe(LibraryUpdated, received.append)

        def publish_many():
            for _ in range(30):
                self.bus.publish(LibraryUpdated())

        threads = [threading.Thread(target=publish_many) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=2)
        self.assertTrue(self.bus.wait_for_idle(timeout=10))
        self.assertEqual(120, len(received))

    def test_handler_exception_does_not_stop_other_handlers(self):
        received = []

        def broken(_event):
            raise RuntimeError("handler failed")

        self.bus.subscribe(LibraryUpdated, broken)
        self.bus.subscribe(LibraryUpdated, received.append)
        self.bus.publish(LibraryUpdated())
        self.assertTrue(self.bus.wait_for_idle())
        self.assertEqual(1, len(received))

    def test_close_is_idempotent(self):
        self.bus.close()
        self.bus.close()
        with self.assertRaises(RuntimeError):
            self.bus.subscribe(LibraryUpdated, lambda event: None)


if __name__ == "__main__":
    unittest.main()
