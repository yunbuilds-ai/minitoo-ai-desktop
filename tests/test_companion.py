from datetime import datetime, timedelta, timezone
from contextlib import nullcontext
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
from time import sleep

from PIL import Image

from antigravity_quota import parse_summary
from content import expired, group_rows, render
from engine import DataWorker, Plan, ScreenWorker, selected_address
from minitoo import CHUNK_RESEND_LIMIT, Display, DisplayError, UnconfirmedImage, lcd_payload, packet
from quota import QuotaError, rows_from
from settings import defaults, load_settings, save_settings, sources_enabled, official_child_environment


class QuotaCases(TestCase):
    def sample(self, provider="Codex", group="Codex", group_id="codex"):
        return dict(provider=provider, group=group, group_id=group_id, window="10080",
                    remaining=73, reset=None, observed=datetime.now(timezone.utc).isoformat())

    def test_dynamic_codex_buckets_and_windows(self):
        rows = rows_from({"rateLimitsByLimitId": {
            "codex": {"primary": {"windowDurationMins": 10080, "usedPercent": 27}},
            "extra": {"limitName": "Extra", "secondary": {"windowDurationMins": 480, "usedPercent": 33}},
        }})
        self.assertEqual([(r["group"], r["minutes"], r["remaining"]) for r in rows],
                         [("Codex", 10080, 73), ("Extra", 480, 67)])
        with self.assertRaises(QuotaError):
            rows_from({"rateLimits": {"primary": None}})

    def test_antigravity_shared_group_and_missing_reset(self):
        rows = parse_summary({"groups": [
            {"id": "shared", "displayName": "Claude and GPT models",
             "buckets": [{"window": "5h", "remaining_fraction": .89,
                          "reset_time": "1970-01-01T00:00:00Z"}]},
            {"id": "future", "displayName": "New team",
             "buckets": [{"window": "unlimited", "remainingFraction": 0}]},
        ]})
        self.assertEqual([(r["group_id"], r["reset"], r["remaining"]) for r in rows],
                         [("shared", None, 89), ("future", None, 0)])

    def test_disabled_sources_do_not_allocate_card_rows(self):
        config = defaults()
        config["codex_enabled"] = False
        config["agy_sources"] = {"@gemini": False, "@claude": True, "@future": False}
        data = {"codex": [self.sample()], "antigravity": [
            self.sample("Antigravity", "Gemini Models", "gemini"),
            self.sample("Antigravity", "Claude and GPT models", "claude"),
            self.sample("Antigravity", "New group", "future"),
        ]}
        self.assertEqual([key[1] for key, rows in group_rows(config, data, "quota")], ["claude"])
        self.assertEqual(render(config, config["pages"][0], data).size, (160, 128))

    def test_disabled_providers_remain_idle(self):
        config = defaults()
        config.update(codex_enabled=False, agy_sources={"@future": False, "@gemini": False, "@claude": False})
        self.assertFalse(sources_enabled(config, "codex"))
        self.assertFalse(sources_enabled(config, "antigravity"))
        with patch.object(DataWorker, "collect") as collect, patch("engine.Hardware"):
            worker = DataWorker(lambda: config, lambda *args, **kwargs: None)
            sleep(.08)
            worker.shutdown.set()
            for thread in worker.threads:
                thread.join(1)
            collect.assert_not_called()

    def test_antigravity_master_switch_stops_all_groups(self):
        config = defaults()
        config["agy_enabled"] = False
        self.assertFalse(sources_enabled(config, "antigravity"))
        data = {"antigravity": [self.sample("Antigravity", "Gemini Models", "gemini")]}
        self.assertEqual(group_rows(config, data, "antigravity"), [])

    def test_expiry_and_single_page(self):
        now = datetime.now(timezone.utc)
        expired_row = dict(self.sample(), observed=(now-timedelta(minutes=8)).isoformat())
        self.assertTrue(expired(expired_row, now))
        config = defaults()
        config["pages"] = [config["pages"][0]]
        plan = Plan(config)
        clock = [1]
        with patch("engine.monotonic", side_effect=lambda: clock[0]):
            self.assertEqual(plan.tick()[0], "quota")
            clock[0] = 120
            self.assertIsNone(plan.tick())
            self.assertEqual(plan.selection, ("quota", 0))


class WindowsCases(TestCase):
    def test_unconfirmed_image_reconnects_once_and_skips_the_same_pixels(self):
        events = Queue()
        now = [0]
        owner = Mock()
        first = Image.new("RGB", (160, 128), "black")
        next_page = Image.new("RGB", (160, 128), "white")
        owner.upload.side_effect = [UnconfirmedImage("ACK missing"), None]

        def wait_for(name, state=None):
            while True:
                event, fields = events.get(timeout=2)
                if event == name and (state is None or fields["value"] == state):
                    return

        with patch("engine.monotonic", side_effect=lambda: now[0]), patch("engine.classic_connected", return_value=True), \
                patch("engine.display_lock", side_effect=lambda: nullcontext()), \
                patch("engine.Display", return_value=owner), \
                patch("engine.rfcomm_pipe", side_effect=lambda *args: nullcontext((None, None, None))) as connect:
            worker = ScreenWorker(lambda event, **fields: events.put((event, fields)))
            try:
                worker.command("connect", "000000000001")
                wait_for("state", "connected")
                worker.submit("first", first)
                wait_for("state", "retry")
                now[0] = 7
                wait_for("state", "connected")
                worker.submit("first", first.copy())
                wait_for("image_skipped")
                worker.submit("next", next_page)
                wait_for("presented")
                self.assertEqual(connect.call_count, 2)
                self.assertEqual([call.args[0] for call in owner.upload.call_args_list], [first, next_page])
            finally:
                worker.command("exit")
                worker.join(2)

    def test_provider_environment_omits_api_keys(self):
        with patch.dict("os.environ", {"OPENAI_API_KEY": "example", "GEMINI_API_KEY": "example",
                                       "HTTPS_PROXY": "http://localhost:9"}, clear=True):
            self.assertEqual(official_child_environment(), {"HTTPS_PROXY": "http://localhost:9"})

    def test_per_user_settings_readback(self):
        with TemporaryDirectory(prefix="MiniToo-") as directory:
            state = Path(directory) / "独立配置" / "settings.json"
            original = defaults()
            original["language"] = "zh"
            original["pages"][0]["enabled"] = False
            original["pages"][1]["seconds"] = 52
            save_settings(state, original)
            self.assertEqual(load_settings(state), original)
            self.assertEqual(len(list(state.parent.iterdir())), 1)

    def test_no_device_and_ambiguous_device(self):
        with patch("engine.discover_devices", return_value=[]):
            self.assertEqual(selected_address(""), "")
        devices = [{"address": f"{index:012X}", "connected": True} for index in range(2)]
        with patch("engine.discover_devices", return_value=devices):
            self.assertEqual(selected_address(""), "")


class ProtocolCases(TestCase):
    def test_requested_resends_keep_the_transaction_open_and_bounded(self):
        ready = packet(4, bytes.fromhex("8B550001"))
        resend = packet(4, bytes.fromhex("8B55010000"))
        ack = packet(4, bytes.fromhex("BD5513010500"))
        image = Image.new("RGB", (160, 128), "black")
        for extra in (0, 1):
            reads = iter((ready, *([resend] * (CHUNK_RESEND_LIMIT + extra)), ack))
            writes = []
            display = Display(writes.append, lambda _: next(reads, b""), lambda *args, **data: None, pace=0)
            if extra:
                with self.assertRaisesRegex(DisplayError, "resend limit"):
                    display.upload(image)
            else:
                display.upload(image)
            self.assertEqual(sum(chunk[4] == 0 for chunk in writes), 1)
            self.assertEqual(writes[-1], writes[1])

    def test_fragmented_ready_and_ack(self):
        ready = packet(4, bytes.fromhex("8B550001"))
        ack = packet(4, bytes.fromhex("BD5513010500"))
        reads = iter((ready[:2], ready[2:], ack[:4], ack[4:]))
        writes = []
        image = Image.new("RGB", (160, 128), "#183146")
        Display(writes.append, lambda _: next(reads, b""), lambda *args, **data: None, pace=0).upload(image)
        self.assertEqual(writes[0][:5], bytes.fromhex("0108008B00"))
        self.assertEqual(b"".join(chunk[11:-3] for chunk in writes[1:]), lcd_payload(image))

    def test_no_ready_never_sends_chunks(self):
        writes = []
        image = Image.new("RGB", (160, 128), "black")
        with self.assertRaisesRegex(DisplayError, "request after START"):
            Display(writes.append, lambda _: b"", lambda *args, **data: None, pace=0).upload(image)
        self.assertEqual(len(writes), 1)

    def test_missing_ack_stops_without_replaying_START(self):
        reads = iter((packet(4, bytes.fromhex("8B550001")),))
        writes = []
        image = Image.new("RGB", (160, 128), "black")
        with self.assertRaisesRegex(DisplayError, "final ACK missing"):
            Display(writes.append, lambda _: next(reads, b""), lambda *args, **data: None, pace=0).upload(image)
        self.assertEqual(sum(chunk[4] == 0 for chunk in writes), 1)
