"""Sending leads to the admin app, against a fake server. Run: python -m unittest discover tests"""

import json
import tempfile
import unittest
from pathlib import Path

import httpx

from harvestradar.leads_sync import dedup_key, push, to_row

LEAD = {"sender": "Alex", "kind": "request", "item_type": "beta", "location": "riverton", "dates": ["03-14"],
        "male": 1, "female": 0, "quote": "求一张男 beta 3/14", "sent_at": "3/9 21:26", "notes": "",
        "group": "本地活动租物品｜壹", "file": "data/collector/inbox/20260128/150000_x_00.png",
        "captured_at": "2026-01-28T15:00:00", "model": "gemini-test", "prompt_version": "v1"}


LIVE_ID = "11111111-1111-1111-1111-111111111111"
GONE_ID = "22222222-2222-2222-2222-222222222222"


class FakeServer:
    """groups: the ids in chat_groups (None: don't check); a row naming another id is refused like Postgres does."""

    def __init__(self, fail=False, groups=None):
        self.fail, self.calls, self.rows, self.groups = fail, [], {}, groups

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if self.fail:
            return httpx.Response(500, json={"error": "down"})
        if request.headers.get("x-ingest-token") != "tok":
            return httpx.Response(401, json={"error": "bad token"})
        if request.method == "GET":
            return httpx.Response(200, json={"groups": [{"id": g, "name": g} for g in self.groups or []]})
        batch = json.loads(request.content)["requests"]
        if self.groups is not None and any(r.get("group_id") and r["group_id"] not in self.groups for r in batch):
            return httpx.Response(500, json={"error": 'insert or update on table "chat_requests" violates '
                                                       'foreign key constraint "chat_requests_group_id_fkey"'})
        new = [r for r in batch if r["dedup_key"] not in self.rows]
        self.rows.update((r["dedup_key"], r) for r in new)
        return httpx.Response(200, json={"received": 1, "inserted": len(new)})


class LeadsSyncTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def write(self, *leads):
        with (self.out / "leads.jsonl").open("a") as f:
            for l in leads:
                f.write(json.dumps(l, ensure_ascii=False) + "\n")

    def push(self, server, token="tok"):
        return push(self.out, "https://x/functions/v1/ingest-chat-requests", token,
                    client=httpx.Client(transport=httpx.MockTransport(server)), log=lambda *_: None)

    def test_sends_once(self):
        self.write(LEAD, {**LEAD, "sender": "Sam", "quote": "求女 alpha"})
        server = FakeServer()
        self.assertEqual(self.push(server), (2, 2))
        self.assertEqual(self.push(server), (0, 0))  # already sent: no request at all
        self.assertEqual(len(server.calls), 1)

        self.write({**LEAD, "sender": "Kim", "quote": "求 beta"})
        self.assertEqual(self.push(server), (1, 1))

    def test_kind_is_sent(self):
        self.assertEqual(to_row(LEAD)["kind"], "request")
        self.assertEqual(to_row({**LEAD, "kind": "group_qr"})["kind"], "group_qr")
        # offer / carpool / anything else never reaches the sync as anything but a request
        self.assertEqual(to_row({**LEAD, "kind": "offer"})["kind"], "request")
        self.assertEqual(to_row({k: v for k, v in LEAD.items() if k != "kind"})["kind"], "request")

    def test_deleted_group_does_not_hold_up_the_batch(self):
        (self.out / "groups.json").write_text(json.dumps([{"id": LIVE_ID, "name": "在抓的群"},
                                                          {"id": GONE_ID, "name": "删掉的群"}]))
        self.write({**LEAD, "group": "在抓的群"}, {**LEAD, "group": "删掉的群", "sender": "Sam"})
        server, logs = FakeServer(groups={LIVE_ID}), []
        got = push(self.out, "https://x/f", "tok", log=logs.append,
                   client=httpx.Client(transport=httpx.MockTransport(server)))
        self.assertEqual(got, (2, 2))
        self.assertEqual({r["group_name"]: r["group_id"] for r in server.rows.values()},
                         {"在抓的群": LIVE_ID, "删掉的群": None})
        self.assertTrue(any("删掉的群" in l for l in logs))
        self.assertEqual(self.push(server), (0, 0))  # marked as sent

    def test_refusal_says_why(self):
        self.write(LEAD)
        logs = []
        push(self.out, "https://x/f", "tok", log=logs.append,
             client=httpx.Client(transport=httpx.MockTransport(FakeServer(fail=True))))
        self.assertIn("down", logs[-1])

    def test_lead_without_sender_is_reported_once(self):
        self.write(LEAD, {**LEAD, "sender": "", "quote": "有租betaitem的吗"})
        logs = []
        push_ = lambda: push(self.out, "https://x/f", "tok", log=logs.append,
                             client=httpx.Client(transport=httpx.MockTransport(FakeServer())))
        self.assertEqual(push_(), (1, 1))
        self.assertEqual(len(logs), 1)
        self.assertIn("有租betaitem的吗", logs[0])
        self.assertEqual(push_(), (0, 0))
        self.assertEqual(len(logs), 1)  # not repeated every run

    def test_failure_is_retried_next_time(self):
        self.write(LEAD)
        self.assertEqual(self.push(FakeServer(fail=True)), (0, 0))
        self.assertEqual(self.push(FakeServer()), (1, 1))

    def test_wrong_token_sends_nothing(self):
        self.write(LEAD)
        self.assertEqual(self.push(FakeServer(), token="nope"), (0, 0))
        self.assertFalse((self.out / "leads_synced.txt").exists())

    def test_row_shape(self):
        row = to_row({**LEAD, "item_type": "season", "male": -1})
        self.assertEqual(row["dedup_key"], dedup_key(LEAD))
        self.assertEqual((row["group_name"], row["screenshot"]), ("本地活动租物品｜壹", "150000_x_00.png"))
        self.assertEqual((row["item_type"], row["male"]), ("unknown", 0))  # the table's check would reject these
        self.assertTrue(row["captured_at"].startswith("2026-01-28T15:00:00"))
        self.assertRegex(row["captured_at"], r"[+-]\d\d:\d\d$")  # local zone added

    def test_same_message_same_key_regardless_of_spacing(self):
        self.assertEqual(dedup_key(LEAD), dedup_key({**LEAD, "quote": "求一张男beta 3/14 "}))
        self.assertNotEqual(dedup_key(LEAD), dedup_key({**LEAD, "group": "城西活动群"}))


if __name__ == "__main__":
    unittest.main()


class SentTimeTest(unittest.TestCase):
    def test_counted_back_from_the_screenshot(self):
        from harvestradar.leads_sync import sent_time
        taken = "2026-10-24T01:24:20"  # a Saturday
        self.assertTrue(sent_time("Thursday 02:07", taken).startswith("2026-10-22T02:07:00"))
        self.assertTrue(sent_time("Yesterday 10:02", taken).startswith("2026-10-23T10:02:00"))
        self.assertTrue(sent_time("4/18 16:15", taken).startswith("2026-04-18T16:15:00"))
        self.assertRegex(sent_time("4/18 16:15", taken), r"[+-]\d\d:\d\d$")  # zone attached

    def test_unknown_or_impossible_is_none(self):
        from harvestradar.leads_sync import sent_time
        taken = "2026-10-24T01:24:20"
        self.assertIsNone(sent_time("12:53", taken))  # later than the screenshot
        self.assertIsNone(sent_time("上周", taken))
        self.assertIsNone(sent_time("Thursday 02:07", None))
        self.assertIsNone(sent_time(None, taken))
