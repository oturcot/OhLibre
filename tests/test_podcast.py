import json
import os
import subprocess
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from downloader import SCHEDULES, TORONTO, next_balado, select_scheduled, sync_balado
from library import Library, episode_filename, ffmpeg, months_ago, publish_audio
from ohdio import discover, episodes, manifest


def fixture(show: str, aired: datetime, media: list[int]) -> str:
    record = {
        "globalId": {"id": "305"}, "broadcastedFirstTimeAt": aired.isoformat(),
        "broadcastedLastTimeAt": aired.isoformat(), "isBroadcastedReplay": False,
        "mediaIds": media, "title": "Épisode complet&nbsp;: test", "summary": "<p>Résumé</p>",
    }
    data = {"typename": "ProgramPage", "program": {"globalId": {"id": show}, "title": f"Émission {show}"}, "episodes": [record]}
    return "<script>window._rcState_ = " + json.dumps({"pages": {"pages": {"/": {"data": data}}}}) + ";</script>"


def probe(path: Path) -> dict:
    return json.loads(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_format", "-of", "json", str(path)], text=True,
    ))["format"]


class DownloadTest(unittest.TestCase):
    def test_filename_rejects_unsafe_or_oversized_identifiers(self) -> None:
        for show, episode_id in (("../302", "305"), ("302", "3/5"), ("302", "1" * 250)):
            with self.subTest(show=show, episode=episode_id), self.assertRaises(ValueError):
                episode_filename("2026-11-16", show, episode_id)

    def test_reuses_existing_unicode_show_directory_without_moving_old_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            library = Library(root, "302")
            old = root / "302" / "2026-11-16-305.mp3"
            old.parent.mkdir()
            old.write_bytes(b"existing audio")
            existing = root / "A\u0300 la une"
            existing.mkdir()
            library.set_show_title("À la une")
            self.assertEqual(library.output, existing)
            self.assertEqual(old.read_bytes(), b"existing audio")

    def test_existing_unindexed_episode_is_not_overwritten(self) -> None:
        aired = datetime(2026, 11, 16, tzinfo=TORONTO)
        episode, = episodes(fixture("302", aired, [101]), "302")
        with tempfile.TemporaryDirectory() as directory:
            library = Library(Path(directory), "302")
            output = Path(directory) / "Émission 302" / "2026-11-16_302_305.mp3"
            output.parent.mkdir()
            output.write_bytes(b"other")
            with self.assertRaises(FileExistsError):
                library.publish(episode, "2026-11-16", "05:30", 1)
            self.assertEqual(output.read_bytes(), b"other")

    def test_identifier_filename_preserves_original_id3_title(self) -> None:
        aired = datetime(2026, 11, 16, tzinfo=TORONTO)
        episode, = episodes(fixture("302", aired, [101]), "302")
        episode = replace(episode, title="Une histoire : de A à Z / suite")
        with tempfile.TemporaryDirectory() as directory:
            library = Library(Path(directory), "302")

            def fake_fetch(media_id: str, path: Path) -> bool:
                ffmpeg("-f", "lavfi", "-i", "sine=frequency=431", "-t", "1",
                       "-ac", "2", "-ar", "44100", "-b:a", "128k",
                       "-write_xing", "0", str(path))
                return True

            with patch("library.fetch", side_effect=fake_fetch):
                self.assertTrue(library.publish(episode, "2026-11-16", "05:30", 1))
            output, = library.output.glob("*.mp3")
            self.assertEqual(output.name, "2026-11-16_302_305.mp3")
            self.assertEqual(probe(output)["tags"]["title"], episode.title)
            with patch("library.fetch") as fetch:
                self.assertTrue(library.publish(replace(episode, title="Titre modifié"),
                                                "2026-11-16", "05:30", 1))
                fetch.assert_not_called()
            self.assertEqual(list(library.output.glob("*.mp3")), [output])

    def test_same_day_episodes_with_the_same_title_have_distinct_paths(self) -> None:
        aired = datetime(2026, 11, 16, tzinfo=TORONTO)
        episode, = episodes(fixture("302", aired, [101]), "302")
        other = replace(episode, id="306", media=("102",))
        with tempfile.TemporaryDirectory() as directory:
            library = Library(Path(directory), "302")
            def fake_fetch(media_id: str, path: Path) -> bool:
                ffmpeg("-f", "lavfi", "-i", "sine=frequency=431", "-t", "1",
                       "-ac", "2", "-ar", "44100", "-b:a", "128k",
                       "-write_xing", "0", str(path))
                return True
            with patch("library.fetch", side_effect=fake_fetch):
                self.assertTrue(library.publish(episode, "2026-11-16", "05:30", 1))
                self.assertTrue(library.publish(other, "2026-11-16", "05:30", 1))
            self.assertEqual({path.name for path in library.output.glob("*.mp3")},
                             {"2026-11-16_302_305.mp3", "2026-11-16_302_306.mp3"})

    def test_missing_completed_episode_is_downloaded_again_at_original_path(self) -> None:
        aired = datetime.now(TORONTO)
        date = aired.date().isoformat()
        episode, = episodes(fixture("3855", aired, [101]), "3855")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            library = Library(root, "3855")
            library.set_show_title(episode.show_title)
            filename = episode_filename(date, "3855", episode.id)
            library.record(episode, date, ["101"], True, filename)
            def fake_fetch(media_id: str, path: Path) -> bool:
                ffmpeg("-f", "lavfi", "-i", "sine=frequency=431", "-t", "1",
                       "-ac", "2", "-ar", "44100", "-b:a", "128k",
                       "-write_xing", "0", str(path))
                return True

            with patch("library.fetch", return_value=False) as fetch:
                self.assertFalse(library.publish(episode, date, "20:30", 1))
                fetch.assert_called_once()
                self.assertFalse((library.output / filename).exists())
            library = Library(root, "3855")
            episode = replace(episode, title="Titre actualisé")
            with patch("library.fetch", side_effect=fake_fetch) as fetch:
                self.assertTrue(library.publish(episode, date, "20:30", 1))
                fetch.assert_called_once()
            output = library.output / filename
            self.assertEqual(probe(output)["tags"]["title"], episode.title)
            self.assertEqual(library.state["entries"][episode.id]["filename"], filename)
            self.assertEqual(library.state["entries"][episode.id]["title"], episode.title)
            with patch("library.fetch") as fetch:
                self.assertTrue(library.publish(episode, date, "20:30", 1))
                fetch.assert_not_called()

    def test_missing_episode_requires_a_persisted_index(self) -> None:
        aired = datetime.now(TORONTO)
        date = aired.date().isoformat()
        episode, = episodes(fixture("3855", aired, [101]), "3855")
        with tempfile.TemporaryDirectory() as directory:
            library = Library(Path(directory), "3855")
            library.state["entries"][episode.id] = {
                "date": date, "media": ["101"], "complete": True,
            }
            with patch("library.fetch", return_value=False) as fetch, self.assertRaises(FileNotFoundError):
                library.publish(episode, date, "20:30", 1)
            fetch.assert_not_called()

    def test_missing_legacy_episode_recovers_its_original_filename(self) -> None:
        aired = datetime.now(TORONTO)
        date = aired.date().isoformat()
        episode, = episodes(fixture("3855", aired, [101]), "3855")
        with tempfile.TemporaryDirectory() as directory:
            library = Library(Path(directory), "3855")
            library.state["entries"][episode.id] = {
                "date": date, "media": ["101"], "complete": True,
            }
            library.save()
            def fake_fetch(media_id: str, path: Path) -> bool:
                ffmpeg("-f", "lavfi", "-i", "sine=frequency=431", "-t", "1",
                       "-ac", "2", "-ar", "44100", "-b:a", "128k",
                       "-write_xing", "0", str(path))
                return True
            with patch("library.fetch", side_effect=fake_fetch):
                self.assertTrue(library.publish(episode, date, "20:30", 1))
            self.assertTrue((library.output / f"{date}-{episode.id}.mp3").is_file())

    def test_missing_episode_check_respects_one_calendar_month(self) -> None:
        now = datetime(2026, 3, 31, 12, tzinfo=TORONTO)
        cutoff = datetime(2026, 2, 28, 12, tzinfo=TORONTO)
        self.assertEqual(months_ago(now, 1), cutoff)

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return now

        with tempfile.TemporaryDirectory() as directory, patch("library.datetime", Clock):
            library = Library(Path(directory), "3855")
            for aired, recent in ((cutoff - timedelta(seconds=1), False), (cutoff, True)):
                episode, = episodes(fixture("3855", aired, [101]), "3855")
                library.record(episode, aired.date().isoformat(), ["101"], True, "missing.mp3")
                with patch("library.fetch", return_value=False) as fetch:
                    if recent:
                        self.assertFalse(library.publish(episode, aired.date().isoformat(), "20:30", 1))
                        with self.assertRaises(FileNotFoundError):
                            library.verify_latest(episode)
                        fetch.assert_called_once()
                    else:
                        self.assertTrue(library.publish(episode, aired.date().isoformat(), "20:30", 1))
                        library.verify_latest(episode)
                        fetch.assert_not_called()

    def test_missing_episode_waits_for_all_segments_and_preserves_a_restored_file(self) -> None:
        aired = datetime.now(TORONTO)
        date = aired.date().isoformat()
        episode, = episodes(fixture("3855", aired, [101]), "3855")
        with tempfile.TemporaryDirectory() as directory:
            library = Library(Path(directory), "3855")
            library.record(episode, date, ["101", "102"], True, "original.mp3")
            with patch("library.fetch") as fetch:
                self.assertFalse(library.publish(episode, date, "20:30", 1))
                fetch.assert_not_called()
            library.state["entries"][episode.id]["media"] = ["101"]
            library.save()

            def restore_during_fetch(media_id: str, path: Path) -> bool:
                path.write_bytes(b"segment")
                (library.output / "original.mp3").write_bytes(b"restored")
                return True

            with patch("library.fetch", side_effect=restore_during_fetch):
                with self.assertRaises(FileExistsError):
                    library.publish(episode, date, "20:30", 1)
            self.assertEqual((library.output / "original.mp3").read_bytes(), b"restored")

    def test_missing_episode_accepts_updated_media_identifiers(self) -> None:
        aired = datetime.now(TORONTO)
        date = aired.date().isoformat()
        episode, = episodes(fixture("3855", aired, [102]), "3855")
        with tempfile.TemporaryDirectory() as directory:
            library = Library(Path(directory), "3855")
            library.record(episode, date, ["101"], True, "original.mp3")

            def fake_fetch(media_id: str, path: Path) -> bool:
                ffmpeg("-f", "lavfi", "-i", "sine=frequency=431", "-t", "1",
                       "-ac", "2", "-ar", "44100", "-b:a", "128k",
                       "-write_xing", "0", str(path))
                return True

            with patch("library.fetch", side_effect=fake_fetch) as fetch:
                self.assertTrue(library.publish(episode, date, "20:30", 1))
            self.assertEqual(fetch.call_args.args[0], "102")
            self.assertEqual(library.state["entries"][episode.id]["media"], ["102"])
            self.assertEqual(probe(library.output / "original.mp3")["tags"]["title"], episode.title)

    def test_index_disappearing_during_recovery_blocks_publication(self) -> None:
        aired = datetime.now(TORONTO)
        date = aired.date().isoformat()
        episode, = episodes(fixture("3855", aired, [101]), "3855")
        with tempfile.TemporaryDirectory() as directory:
            library = Library(Path(directory), "3855")
            library.record(episode, date, ["101"], True, "original.mp3")

            def lose_index(media_id: str, path: Path) -> bool:
                path.write_bytes(b"segment")
                library.index.unlink()
                return True

            with patch("library.fetch", side_effect=lose_index):
                with self.assertRaisesRegex(FileNotFoundError, "Index .* introuvable"):
                    library.publish(episode, date, "20:30", 1)
            self.assertFalse((library.output / "original.mp3").exists())

    def test_disappearing_index_blocks_downloads_and_is_not_recreated(self) -> None:
        aired = datetime.now(TORONTO)
        episode, = episodes(fixture("3855", aired, [101]), "3855")
        with tempfile.TemporaryDirectory() as directory:
            library = Library(Path(directory), "3855")
            library.save()
            library.index.unlink()
            with patch("library.fetch") as fetch:
                with self.assertRaisesRegex(FileNotFoundError, "Index .* introuvable"):
                    library.publish(episode, aired.date().isoformat(), "20:30", 1)
                with self.assertRaisesRegex(FileNotFoundError, "Index .* introuvable"):
                    library.save()
                with self.assertRaisesRegex(FileNotFoundError, "Index .* introuvable"):
                    library.refresh_titles([], aired)
                fetch.assert_not_called()
            self.assertFalse(library.index.exists())
            library.index.write_text('{"floor": "", "entries": {}}', encoding="utf-8")
            library.save()

    def test_prune_preserves_active_entries_and_blocks_old_redownloads(self) -> None:
        now = datetime(2026, 3, 31, 12, tzinfo=TORONTO)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            library = Library(root, "789")
            output = root / "existing.mp3"
            output.write_bytes(b"audio")
            library.state["entries"] = {
                "old": {"date": "2026-01-30", "media": ["101"], "complete": True},
                "boundary": {"date": "2026-01-31", "media": ["102"], "complete": True},
                "partial": {"date": "2025-01-01", "media": ["103"], "complete": False},
                "active": {"date": "2025-01-01", "media": ["104"], "complete": True,
                           "title_started": now.isoformat(),
                           "title_next": now.isoformat(),
                           "title_until": (now + timedelta(days=1)).isoformat()},
            }
            library.save()
            library.prune(now)
            library = Library(root, "789")
            self.assertEqual(set(library.state["entries"]), {"boundary", "partial", "active"})
            self.assertEqual(library.state["retained_since"], "2026-01-31")
            self.assertEqual(output.read_bytes(), b"audio")
            old, = episodes(fixture("789", now - timedelta(days=100), [101]), "789")
            with patch("library.fetch") as fetch:
                self.assertTrue(library.publish(old, "2025-12-21", "12:00", 1))
                fetch.assert_not_called()
            library.prune(now + timedelta(days=2))
            self.assertNotIn("active", library.state["entries"])
            self.assertIn("partial", library.state["entries"])
            library.prune(now - timedelta(days=90))
            self.assertEqual(library.state["retained_since"], "2026-02-02")

    def test_prune_does_not_prevent_first_old_episode(self) -> None:
        now = datetime(2026, 3, 31, 12, tzinfo=TORONTO)
        old, = episodes(fixture("789", now - timedelta(days=100), [101]), "789")
        with tempfile.TemporaryDirectory() as directory:
            library = Library(Path(directory), "789")
            library.prune(now)
            with patch("library.fetch", return_value=False) as fetch:
                self.assertFalse(library.publish(old, old.aired.date().isoformat(), "12:00", 1))
                fetch.assert_called_once()

    def test_prune_allows_retry_of_old_first_balado_after_restart(self) -> None:
        now = datetime(2026, 3, 31, 12, tzinfo=TORONTO)
        old, = episodes(fixture("789", now - timedelta(days=100), [101]), "789")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            library = Library(root, "789")
            with patch("library.fetch", return_value=False):
                self.assertFalse(sync_balado([old], library, now))
            library = Library(root, "789")
            library.prune(now)
            with patch("library.fetch", return_value=False) as fetch:
                self.assertFalse(sync_balado([old], library, now))
                fetch.assert_called_once()

    def test_prune_restores_state_if_index_save_fails(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            library = Library(Path(directory), "789")
            library.state["entries"]["old"] = {
                "date": "2025-01-01", "media": ["101"], "complete": True,
            }
            library.save()
            with patch.object(library, "save", side_effect=OSError("disk full")):
                with self.assertRaisesRegex(OSError, "disk full"):
                    library.prune(datetime(2026, 3, 31, tzinfo=TORONTO))
            self.assertIn("old", library.state["entries"])
            self.assertNotIn("retained_since", library.state)
            library.prune(datetime(2026, 3, 31, tzinfo=TORONTO))
            self.assertNotIn("old", Library(Path(directory), "789").state["entries"])

    def test_failed_second_download_does_not_publish_and_resumes_after_restart(self) -> None:
        show = "3858"
        schedule = SCHEDULES[show]
        slot = schedule.next_start(datetime(2026, 11, 16, tzinfo=TORONTO))
        ep, = episodes(fixture(show, slot - timedelta(minutes=10), [101, 102]), show)
        with tempfile.TemporaryDirectory() as directory:
            library = Library(Path(directory), show)
            fetches: list[str] = []
            second_available = False

            def fake_fetch(media_id: str, path: Path) -> bool:
                fetches.append(media_id)
                self.assertEqual(list(library.output.glob("*.mp3")), [])
                if media_id == "102" and not second_available:
                    return False
                ffmpeg("-f", "lavfi", "-i", "sine=frequency=431", "-t", "1",
                       "-ac", "2", "-ar", "44100", "-b:a", "128k",
                       "-write_xing", "0", str(path))
                return True

            day = slot.date().isoformat()
            with patch("library.manifest", return_value="https://example.test/stream"), \
                 patch("library.fetch", side_effect=fake_fetch):
                self.assertFalse(library.publish(ep, day, schedule.tag_hour, schedule.parts))

            self.assertEqual(list(library.output.glob("*.mp3")), [])
            self.assertNotIn(ep.id, library.state["entries"])
            self.assertTrue((library.work / "101.mp3").is_file())
            library = Library(Path(directory), show)
            second_available = True
            with patch("library.manifest", return_value="https://example.test/stream"), \
                 patch("library.fetch", side_effect=fake_fetch):
                self.assertTrue(library.publish(ep, day, schedule.tag_hour, schedule.parts))
            output, = library.output.glob("*.mp3")
            self.assertAlmostEqual(float(probe(output)["duration"]), 2, delta=0.15)
            self.assertEqual(fetches, ["101", "102", "102"])
            self.assertEqual(library.state["entries"][ep.id]["media"], ["101", "102"])
            self.assertFalse((library.work / "101.mp3").exists())
            self.assertFalse((library.work / "102.mp3").exists())

    def test_three_segments_wait_for_full_list_and_all_manifests(self) -> None:
        aired = datetime(2026, 11, 16, tzinfo=TORONTO)
        episode, = episodes(fixture("3858", aired, [103, 101]), "3858")
        with tempfile.TemporaryDirectory() as directory:
            library = Library(Path(directory), "3858")
            with patch("library.fetch") as fetch, patch("library.manifest") as manifest:
                self.assertFalse(library.publish(episode, "2026-11-16", "14:00", 3))
                fetch.assert_not_called()
                manifest.assert_not_called()
                episode = replace(episode, media=("103", "101", "102"))
                manifest.side_effect = ["https://example.test/stream", None]
                self.assertFalse(library.publish(episode, "2026-11-16", "14:00", 3))
                fetch.assert_not_called()
            self.assertEqual(list(library.output.glob("*.mp3")), [])
            self.assertNotIn(episode.id, library.state["entries"])
            downloads = []

            def fake_fetch(media_id: str, path: Path) -> bool:
                self.assertEqual(list(library.output.glob("*.mp3")), [])
                downloads.append(media_id)
                ffmpeg("-f", "lavfi", "-i", f"sine=frequency={int(media_id) * 4}",
                       "-t", "1", "-ac", "2", "-ar", "44100", "-b:a", "128k",
                       "-write_xing", "0", str(path))
                return True

            with patch("library.manifest", return_value="https://example.test/stream"), \
                 patch("library.fetch", side_effect=fake_fetch), \
                 patch("library.publish_audio", wraps=publish_audio) as publish:
                self.assertTrue(library.publish(episode, "2026-11-16", "14:00", 3))
                publish.assert_called_once()
                self.assertEqual(publish.call_args.args[5], ["103", "101", "102"])
            self.assertEqual(downloads, ["103", "101", "102"])
            output, = library.output.glob("*.mp3")
            self.assertAlmostEqual(float(probe(output)["duration"]), 3, delta=0.2)

    def test_legacy_partial_keeps_path_and_audio_until_all_segments_arrive(self) -> None:
        aired = datetime(2026, 11, 16, tzinfo=TORONTO)
        episode, = episodes(fixture("3858", aired, [101]), "3858")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            library = Library(root, "3858")

            def fake_fetch(media_id: str, path: Path) -> bool:
                ffmpeg("-f", "lavfi", "-i", "sine=frequency=431", "-t", "1",
                       "-ac", "2", "-ar", "44100", "-b:a", "128k",
                       "-write_xing", "0", str(path))
                return True

            with patch("library.manifest", return_value="https://example.test/stream"), \
                 patch("library.fetch", side_effect=fake_fetch):
                self.assertTrue(library.publish(episode, "2026-11-16", "13:00", 1))
                library.state["entries"][episode.id]["complete"] = False
                library.save()
                fake_fetch("101", library.work / "101.mp3")
                output, = library.output.glob("*.mp3")
                due = datetime.fromisoformat(library.state["entries"][episode.id]["title_next"])
                updated = replace(episode, title="Titre corrigé", summary="Résumé corrigé")
                library.refresh_titles([updated], due)
                self.assertEqual(list(library.output.glob("*.mp3")), [output])
                self.assertEqual(probe(output)["tags"]["title"], updated.title)
                complete = replace(updated, media=("101", "102"))
                before = output.read_bytes()
                with patch("library.manifest", return_value=None), patch("library.fetch") as fetch:
                    self.assertFalse(library.publish(complete, "2026-11-16", "13:00", 2))
                    fetch.assert_not_called()
                self.assertEqual(output.read_bytes(), before)
                self.assertFalse(library.state["entries"][episode.id]["complete"])
                self.assertTrue(library.publish(complete, "2026-11-16", "13:00", 2))

            library = Library(root, "3858")
            library.set_show_title(episode.show_title)
            self.assertEqual(list(library.output.glob("*.mp3")), [output])
            self.assertAlmostEqual(float(probe(output)["duration"]), 2, delta=0.15)
            final = replace(complete, title="Titre définitif")
            library.refresh_titles([final], due + timedelta(minutes=15))
            self.assertEqual(list(library.output.glob("*.mp3")), [output])
            self.assertEqual(probe(output)["tags"]["title"], final.title)
            self.assertEqual(probe(output)["tags"]["description"], final.summary)

    def test_six_shows_publish_only_complete_episodes_once(self) -> None:
        for show, schedule in SCHEDULES.items():
            with self.subTest(show=show), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                library = Library(root, show)
                slot = schedule.next_start(datetime(2026, 11, 16, tzinfo=TORONTO))
                aired = slot - timedelta(minutes=10)
                ep, = episodes(fixture(show, aired, [101]), show)
                self.assertEqual(ep.title, "Épisode complet : test")
                self.assertEqual(ep.summary, "Résumé")
                self.assertIs(select_scheduled([ep], schedule, slot.date()), ep)
                fetches: list[str] = []

                def fake_fetch(media_id: str, path: Path) -> bool:
                    fetches.append(media_id)
                    ffmpeg("-f", "lavfi", "-i", f"sine=frequency={330 + int(media_id)}",
                           "-t", "1", "-ac", "2", "-ar", "44100", "-b:a", "128k",
                           "-write_xing", "0", str(path))
                    return True

                with patch("library.manifest", return_value="https://example.test/stream"), \
                     patch("library.fetch", side_effect=fake_fetch):
                    day = slot.date().isoformat()
                    if schedule.parts > 1:
                        self.assertFalse(library.publish(ep, day, schedule.tag_hour, schedule.parts))
                        self.assertEqual(list(library.output.glob("*.mp3")), [])
                        self.assertEqual(fetches, [])
                        ep, = episodes(fixture(show, aired, [101, 102, 102]), show)
                        with patch("library.manifest", side_effect=["https://example.test/stream", None]), \
                             patch("library.fetch") as unavailable:
                            self.assertFalse(library.publish(ep, day, schedule.tag_hour, schedule.parts))
                            unavailable.assert_not_called()
                        self.assertEqual(list(library.output.glob("*.mp3")), [])
                    self.assertTrue(library.publish(ep, day, schedule.tag_hour, schedule.parts))
                    path, = list(library.output.glob("*.mp3"))
                    before = probe(path)
                    self.assertAlmostEqual(float(before["duration"]), schedule.parts, delta=0.15)
                    self.assertEqual(before["tags"]["date"], f"{day}T{schedule.tag_hour}")
                    self.assertEqual(before["tags"]["description"], ep.summary)
                    self.assertEqual(before["tags"]["comment"], ep.summary)
                    library = Library(root, show)
                    self.assertTrue(library.publish(ep, day, schedule.tag_hour, schedule.parts))
                    self.assertTrue(library.publish(replace(ep, id="306"), day, schedule.tag_hour, 1))
                    self.assertTrue(library.publish(replace(ep, id="307", replay=True, media=("999",)),
                                                    day, schedule.tag_hour, 1))
                    self.assertEqual(fetches, ["101", "102"] if schedule.parts == 2 else ["101"])
                    self.assertEqual(list(library.output.glob("*.mp3")), [path])

    def test_replay_is_selected_by_last_airing_but_original_has_priority(self) -> None:
        schedule = SCHEDULES["3855"]
        slot = schedule.next_start(datetime(2026, 11, 16, tzinfo=TORONTO))
        ep, = episodes(fixture("3855", slot, [101]), "3855")
        replay = replace(ep, id="306", aired=slot - timedelta(days=14), replay=True)
        self.assertIs(select_scheduled([replay], schedule, slot.date()), replay)
        self.assertIs(select_scheduled([replay, ep], schedule, slot.date()), ep)

    def test_unlisted_show_uses_local_times_and_adopts_new_episodes(self) -> None:
        aired = datetime(2026, 3, 8, 1, 15, tzinfo=TORONTO)
        self.assertEqual(next_balado(aired).isoformat(), "2026-03-08T06:00:00-04:00")
        original, = episodes(fixture("789", aired, [101]), "789")
        older = replace(original, id="400", aired=aired - timedelta(days=1), media=("102",))
        newer = replace(original, id="401", aired=aired + timedelta(days=1), media=("103",))
        with tempfile.TemporaryDirectory() as directory:
            library = Library(Path(directory), "789")
            with patch.object(library, "publish", return_value=True) as publish:
                self.assertTrue(sync_balado([older, original, newer], library, aired))
                publish.assert_called_once_with(original, "2026-03-08", "01:15", 1)
                publish.reset_mock()
                self.assertTrue(sync_balado([older, newer], library, newer.aired))
                publish.assert_called_once_with(newer, "2026-03-09", "01:15", 1)


@unittest.skipUnless(os.environ.get("OHDIO_LIVE_TEST") == "1", "test réseau sur demande")
class PublicStreamsTest(unittest.TestCase):
    def test_public_audio_for_six_shows(self) -> None:
        for show, schedule in SCHEDULES.items():
            with self.subTest(show=show):
                for attempt in range(3):
                    try:
                        discovered = discover(show, schedule.radio)
                        latest = next(ep for ep in discovered if schedule.accepts(ep)
                                      and not ep.replay and len(ep.media) >= schedule.parts)
                        for media_id in latest.media:
                            url = manifest(media_id)
                            self.assertIsNotNone(url, f"{show}/{media_id}: aucun flux HLS")
                            assert url is not None
                            ffmpeg("-rw_timeout", "20000000", "-i", url, "-map", "0:a:0",
                                   "-t", "2", "-f", "null", "-")
                    except (URLError, subprocess.CalledProcessError) as error:
                        if attempt == 2:
                            raise error
                    else:
                        break
