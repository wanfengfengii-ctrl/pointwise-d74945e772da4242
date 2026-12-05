import argparse
import json
import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from handover.http_api import build_server
from press.settlement import PressSettlement
from tests.support import RoomCase


class WithdrawalBench(RoomCase):
    def issue(self, draft_id="D", text="入口甲"):
        draft = self.request("PUT", f"/drafts/{draft_id}", {
            "text": text, "width": 12, "lines_per_page": 1,
        }, status=201)
        return self.request("POST", "/editions", {
            "draft_id": draft_id, "revision": draft["revision"],
        }, status=201)

    @contextmanager
    def hold_dispatch(self, order_id):
        held = []
        report = PressSettlement.report

        def intercept(settlement, intent_id, owner, *args, **kwargs):
            if owner == order_id and not held:
                held.append(((intent_id, owner, *args), kwargs))
                return None
            return report(settlement, intent_id, owner, *args, **kwargs)

        with patch.object(PressSettlement, "report", intercept):
            yield held

    def replay(self, held):
        self.assertEqual(len(held), 1, "Expected one captured dispatch")
        args, kwargs = held[0]
        return self.server.room.resume.dispatcher.press.report(*args, **kwargs)

    @contextmanager
    def device_unavailable(self):
        device = self.server.room.device
        old_timeout = device.execute("PRAGMA busy_timeout").fetchone()[0]
        lock = sqlite3.connect(Path(self.data_dir) / "press.sqlite3", timeout=1)
        try:
            lock.execute("BEGIN EXCLUSIVE")
            device.execute("PRAGMA busy_timeout = 50")
            yield
        finally:
            lock.close()
            device.execute(f"PRAGMA busy_timeout = {old_timeout}")


class DeviceBoundaryProbe(WithdrawalBench):
    def test_held_dispatch_across_reopen(self):
        edition = self.issue()
        with self.hold_dispatch("J") as held:
            order = self.order(edition_id=edition["edition_id"], page=1)
        self.assertEqual(order["state"], "pending")
        self.assertEqual(self.press()["actions"], [])
        self.reopen()
        self.assertEqual(self.status(), order)
        self.assertEqual(self.press()["count"], 0)
        with self.device_unavailable():
            with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                self.server.room.device.execute("SELECT COUNT(*) FROM feeds").fetchone()
        reply = self.replay(held)
        self.assertEqual((reply.outcome, reply.paper_id), ("printed", "P1"))
        self.assertEqual(self.replay(held), reply)
        device = self.press()
        self.assertEqual(device["count"], 1)
        self.assertEqual(device["feeds"][0]["text"], "入口甲")
        self.assertEqual(self.status()["state"], "pending")
        print(json.dumps({"case": "held_dispatch", "device": device["feeds"],
                          "office": self.status()}, ensure_ascii=False), flush=True)

    def test_lost_reply_after_output(self):
        self.reopen(faults={"J": "after"})
        edition_id = self.issue()["edition_id"]
        order = self.order(edition_id=edition_id, page=1)
        self.assertEqual(order["state"], "pending")
        original = self.press()
        self.assertEqual(original["count"], 1)
        self.reopen()
        resolved = self.order(edition_id=edition_id, page=1)
        self.assertEqual((resolved["state"], resolved["paper_id"]), ("printed", "P1"))
        receipt = self.deliver("P1")
        self.assertEqual(receipt, self.receipt())
        self.assertEqual(self.press()["feeds"], original["feeds"])
        print(json.dumps({"case": "lost_reply", "receipt": receipt,
                          "feeds": self.press()["count"]}, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description="Print room boundary fixtures")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("probe")
    serve = commands.add_parser("serve")
    serve.add_argument("--host", choices=("127.0.0.1",), required=True)
    serve.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    if args.command == "probe":
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(DeviceBoundaryProbe)
        return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1
    with tempfile.TemporaryDirectory(prefix="print-room-preview-") as directory:
        with build_server(directory, host=args.host, port=args.port) as server:
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
