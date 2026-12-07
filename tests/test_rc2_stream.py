"""RC2 regressions for protocol fences and quota display coalescing."""
from collections import deque
from datetime import datetime, timedelta, timezone
from io import BytesIO
from random import Random
from unittest import TestCase
from unittest.mock import patch

from PIL import Image

from engine import Plan
from minitoo import Display, FrameReader, MAX_JPEG_BYTES, UnconfirmedImage, lcd_payload, packet
from settings import defaults

READY_BYTES = bytes.fromhex("010700048b550001ec0002")
ACK_BYTES = bytes.fromhex("01090004bd5513010500380102")


class StreamTests(TestCase):
    def setUp(self):
        self.writes = []
        self.events = []
        self.image = Image.new("RGB", (160, 128), "#173146")
        self.heartbeat = packet(4, b"\xF7\x55\x01\x02")

    def recorder(self, name, **data):
        self.events.append((name, data))

    def test_goldens_from_p2(self):
        self.assertEqual(packet(0x8B, b"\x00\x81\x12\x00\x00").hex(), "0108008b0081120000260102")
        self.assertEqual(packet(4, bytes.fromhex("8b550001")), READY_BYTES)
        self.assertEqual(packet(4, bytes.fromhex("bd5513010500")), ACK_BYTES)
        self.assertEqual(packet(4, bytes.fromhex("8b55010000")).hex(), "010800048b55010000ed0002")

    def test_all_split_points_and_coalescing(self):
        data_inside = packet(4, b"\xF7\x55\x01" + READY_BYTES + b"\x02")
        joined = data_inside + READY_BYTES + ACK_BYTES
        for split in range(1, len(joined)):
            with self.subTest(split=split):
                read = iter((joined[:split], joined[split:]))
                parser = FrameReader(lambda _: next(read, b""))
                from time import monotonic
                deadline = monotonic()+1
                for framed in (data_inside, READY_BYTES, ACK_BYTES):
                    self.assertEqual(parser.next(deadline)[1], framed[3:-3])
                self.assertIsNone(parser.next(deadline))

    def test_bad_checksum_resynchronizes(self):
        bad = READY_BYTES[:-3] + b"\x00\x00\x02"
        parser = FrameReader(lambda _: b"")
        parser.append(b"\x12\x02" + bad + ACK_BYTES)
        self.assertEqual(parser.buffered()[1], ACK_BYTES[3:-3])

    def test_idle_heartbeat_fragment_is_not_discarded(self):
        pending = deque([self.heartbeat[:6], b""])
        replies = iter([self.heartbeat[6:] + READY_BYTES, ACK_BYTES])
        display = Display(self.writes.append, lambda _: next(replies, b""),
                          self.recorder, pace=0, poll=lambda: pending.popleft() if pending else b"")
        display.health()
        display.upload(self.image)
        self.assertIn(("heartbeat", {"phase": "before_start"}), self.events)
        self.assertEqual(sum(name == "image_ack" for name, _ in self.events), 1)

    def test_ack_buffered_with_ready_does_not_commit(self):
        replies = iter([READY_BYTES + ACK_BYTES])
        display = Display(self.writes.append, lambda _: next(replies, b""), self.recorder, pace=0)
        with self.assertRaises(UnconfirmedImage):
            display.upload(self.image)
        self.assertNotIn("image_ack", [name for name, _ in self.events])

    def test_early_ack_before_last_write_is_discarded(self):
        chunks = (len(lcd_payload(self.image)) + 255)//256
        early_returned = False

        def poll():
            nonlocal early_returned
            if not early_returned and len(self.writes) == chunks:
                early_returned = True
                return ACK_BYTES
            return b""

        replies = iter([READY_BYTES, self.heartbeat + ACK_BYTES])
        display = Display(self.writes.append, lambda _: next(replies, b""), self.recorder, pace=0, poll=poll)
        display.upload(self.image)
        self.assertTrue(early_returned)
        self.assertIn(("unmatched_image_reply", {"phase": "await_ack"}), self.events)
        self.assertEqual(sum(name == "image_ack" for name, _ in self.events), 1)

    def test_jpeg_budget_even_for_photo_noise(self):
        noisy = Image.frombytes("RGB", (160, 128), Random(81).randbytes(160*128*3))
        payload = lcd_payload(noisy)
        self.assertLessEqual(len(payload), MAX_JPEG_BYTES+11)
        self.assertEqual(int.from_bytes(payload[7:11], "big"), len(payload[11:]))
        with Image.open(BytesIO(payload[11:])) as decoded:
            self.assertEqual(decoded.size, (160, 128))


class SchedulerTests(TestCase):
    def test_display_timestamp_alone_does_not_send_and_manual_refresh_does(self):
        config = defaults()
        self.assertFalse(config["rotate"])
        self.assertEqual([p["id"] for p in config["pages"] if p["enabled"]], ["quota"])
        plan = Plan(config)
        now = datetime.now(timezone.utc)
        time = [10]
        row = dict(provider="Codex", group="Codex", group_id="codex", window="10080",
                   remaining=80, reset=None, observed=(now-timedelta(seconds=85)).isoformat())
        with patch("engine.monotonic", side_effect=lambda: time[0]):
            plan.update("codex", [row])
            self.assertEqual(plan.tick()[0], "quota")
            time[0] += 60
            plan.update("codex", [dict(row, observed=now.isoformat())])
            self.assertIsNone(plan.tick())
            time[0] += 3
            plan.update("codex", [dict(row, observed=now.isoformat(), remaining=79)])
            self.assertEqual(plan.tick()[0], "quota")
            self.assertFalse(plan.manual_emission)
            plan.request_refresh()
            self.assertEqual(plan.tick()[0], "quota")
            self.assertTrue(plan.manual_emission)
