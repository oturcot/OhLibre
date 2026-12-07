import os
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, time, timedelta
from pathlib import Path
from threading import Event
from unittest.mock import patch

from downloader import SCHEDULES, TORONTO, main, run
from library import Library, ffmpeg
from ohdio import Episode


class StartupTest(unittest.TestCase):
    def test_recovers_older_indexed_episodes_present_on_ohdio(self) -> None:
        now = datetime(2026, 3, 30, 20, tzinfo=TORONTO)

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return now

        for show in ("3855", "789"):
            with self.subTest(show=show), tempfile.TemporaryDirectory() as directory, \
                 patch("library.datetime", Clock), patch("downloader.datetime", Clock):
                root = Path(directory)
                latest = Episode("2", "Récent", "", now - timedelta(hours=2),
                                 now - timedelta(hours=2), False, ("102",), "Émission")
                old = Episode("1", "Ancien", "", now - timedelta(days=4),
                              now - timedelta(days=4), False, ("101",), "Émission")
                library = Library(root, show)
                library.set_show_title("Émission")
                library.record(old, old.aired.date().isoformat(), ["101"], True, "old.mp3")
                library.record(latest, latest.aired.date().isoformat(), ["102"], True, "latest.mp3")
                (library.output / "latest.mp3").write_bytes(b"existing")
                if show == "789":
                    library.state["floor"] = latest.aired.isoformat()
                    library.save()

                def fetch(media_id, path):
                    ffmpeg("-f", "lavfi", "-i", "sine=frequency=431", "-t", "1",
                           "-ac", "2", "-ar", "44100", "-b:a", "128k",
                           "-write_xing", "0", str(path))
                    return True

                with patch("downloader.discover", return_value=[latest, old]), \
                     patch("library.fetch", side_effect=fetch) as download:
                    run(show, root, Event(), True)
                self.assertEqual(download.call_count, 1)
                self.assertEqual(download.call_args.args[0], "101")
                self.assertTrue((library.output / "old.mp3").is_file())
                self.assertEqual((library.output / "latest.mp3").read_bytes(), b"existing")

    def test_startup_prunes_index_before_discovery(self) -> None:
        now = datetime(2026, 3, 31, 12, tzinfo=TORONTO)

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return now

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            library = Library(root, "789")
            library.state["entries"]["old"] = {
                "date": "2025-01-01", "media": ["101"], "complete": True,
            }
            library.save()
            with patch("downloader.datetime", Clock), patch("downloader.discover", return_value=[]):
                run("789", root, Event(), True)
            library = Library(root, "789")
            self.assertNotIn("old", library.state["entries"])
            self.assertEqual(library.state["retained_since"], "2026-01-31")

    def test_startup_logs_the_running_release_version(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"OHDIO_SHOWS": "302", "OHDIO_OUTPUT": directory,
                                         "OHDIO_VERSION": "0.4.2-beta.1"}), \
                 patch("sys.argv", ["downloader.py", "--once"]), \
                 patch("downloader.signal.signal"), patch("downloader.run"), \
                 self.assertLogs(level="INFO") as logs:
                main()
            self.assertTrue(any("Démarrage" in line and "0.4.2-beta.1" in line
                                for line in logs.output))

    def test_startup_and_title_checks_do_not_download_before_last_segment_end(self) -> None:
        for show, start in (
            ("3858", datetime(2026, 11, 16, 12, 10, tzinfo=TORONTO)),
            ("52", datetime(2026, 11, 22, 13, 6, tzinfo=TORONTO)),
        ):
            with self.subTest(show=show), tempfile.TemporaryDirectory() as directory:
                episode = Episode("1", "Titre", "", start, start, False,
                                  ("101", "102"), "Émission")
                class Clock(datetime):
                    @classmethod
                    def now(cls, tz=None):
                        return start

                with patch("downloader.datetime", Clock), \
                     patch("downloader.discover", return_value=[episode]), \
                     patch.object(Library, "publish") as publish, \
                     patch.object(Library, "next_title_check", return_value=start):
                    run(show, Path(directory), Event(), True)
                    publish.assert_not_called()

    def test_polling_starts_at_last_end_and_repeats_until_complete(self) -> None:
        cases = (
            ("3858", SCHEDULES["3858"], datetime(2026, 11, 16, 13, tzinfo=TORONTO)),
            ("52", SCHEDULES["52"], datetime(2026, 11, 22, 14, tzinfo=TORONTO)),
            ("999", replace(SCHEDULES["3858"], last_end=time(15), parts=4),
             datetime(2026, 11, 16, 15, tzinfo=TORONTO)),
        )
        for show, schedule, start in cases:
            with self.subTest(show=show), tempfile.TemporaryDirectory() as directory:
                class Clock(datetime):
                    current = start

                    @classmethod
                    def now(cls, tz=None):
                        return cls.current

                class StopAfterThreeWaits(Event):
                    waits = 0

                    def wait(self, timeout=None):
                        self.waits += 1
                        Clock.current += timedelta(seconds=timeout)
                        if self.waits == 3:
                            self.set()
                        return self.is_set()

                checks = []
                episode = Episode("1", "Titre", "", start - timedelta(hours=1),
                                  start, False, ("101",), "Émission")

                def discover(show_id, radio):
                    checks.append(Clock.current)
                    return [episode]

                with patch.dict(SCHEDULES, {show: schedule}), \
                     patch("downloader.datetime", Clock), \
                     patch("downloader.discover", side_effect=discover), \
                     patch.object(Library, "publish", side_effect=[False, False, True]) as publish, \
                     patch.object(Library, "next_title_check", return_value=None):
                    run(show, Path(directory), StopAfterThreeWaits(), False)
                self.assertEqual(checks, [start, start + timedelta(minutes=5),
                                          start + timedelta(minutes=10)])
                self.assertEqual(publish.call_count, 3)
                self.assertEqual(publish.call_args.args[-1], schedule.parts)
                self.assertEqual(Clock.current, schedule.next_start(start))

    def test_incomplete_episode_polling_stops_at_midnight(self) -> None:
        start = datetime(2026, 11, 16, 23, 55, tzinfo=TORONTO)
        class Clock(datetime):
            current = start

            @classmethod
            def now(cls, tz=None):
                return cls.current

        class StopAfterTwoWaits(Event):
            waits = 0

            def wait(self, timeout=None):
                self.waits += 1
                Clock.current += timedelta(seconds=timeout)
                if self.waits == 2:
                    self.set()
                return self.is_set()

        episode = Episode("1", "Titre", "", start, start, False, ("101",), "Émission")
        with tempfile.TemporaryDirectory() as directory, \
             patch("downloader.datetime", Clock), \
             patch("downloader.discover", return_value=[episode]) as discover, \
             patch.object(Library, "publish", return_value=False) as publish, \
             patch.object(Library, "next_title_check", return_value=None):
            run("3858", Path(directory), StopAfterTwoWaits(), False)
            discover.assert_called_once()
            publish.assert_called_once()
        self.assertEqual(Clock.current, datetime(2026, 11, 17, 13, tzinfo=TORONTO))
