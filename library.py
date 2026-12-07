import json
import logging
import re
import subprocess
import unicodedata
from calendar import monthrange
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import NotRequired, TypedDict
from zoneinfo import ZoneInfo

from ohdio import Episode, manifest


TORONTO = ZoneInfo("America/Toronto")


def months_ago(now: datetime, months: int) -> datetime:
    local = now.astimezone(TORONTO)
    year, month = divmod(local.year * 12 + local.month - 1 - months, 12)
    month += 1
    return local.replace(year=year, month=month,
                         day=min(local.day, monthrange(year, month)[1]))


class Entry(TypedDict):
    date: str
    media: list[str]
    complete: bool
    filename: NotRequired[str]
    title: NotRequired[str]
    summary: NotRequired[str]
    title_started: NotRequired[str]
    title_next: NotRequired[str]
    title_until: NotRequired[str]


class State(TypedDict):
    floor: str
    entries: dict[str, Entry]
    retained_since: NotRequired[str]


def ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-xerror",
                    "-y", *args], check=True, timeout=900)


def fetch(media_id: str, path: Path) -> bool:
    url = manifest(media_id)
    if url is None:
        logging.info("Média %s pas encore accessible", media_id)
        return False
    temp = path.with_suffix(".tmp")
    try:
        ffmpeg("-rw_timeout", "20000000", "-i", url, "-map", "0:a:0", "-map_metadata", "-1",
               "-ac", "2", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "128k",
               "-write_xing", "0", "-f", "mp3", str(temp))
        temp.replace(path)
        logging.info("Média %s téléchargé", media_id)
    finally:
        temp.unlink(missing_ok=True)
    return True


def episode_filename(date: str, title: str) -> str:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise ValueError(f"Date de fichier invalide : {date!r}")
    title = unicodedata.normalize("NFC", re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", title))
    title = " ".join(title.split()).strip(" .")
    title = title.encode("utf-8")[:239].decode("utf-8", errors="ignore").rstrip(" .")
    if not title:
        raise ValueError("Titre d'épisode inutilisable comme nom de fichier")
    return f"{date}_{title}.mp3"


def publish_audio(output: Path, work: Path, episode: Episode, date: str, hour: str,
                  media: list[str], summary: str) -> None:
    playlist = work / "concat.txt"
    playlist.write_text("".join(f"file '{mid}.mp3'\n" for mid in media), encoding="ascii")
    temp = output.with_name(f".{output.stem}.tmp")
    try:
        date_tag = f"{date}T{hour}"
        metadata = ["-metadata", f"title={episode.title}", "-metadata", f"date={date_tag}"]
        if summary:
            metadata.extend(["-metadata", f"description={summary}",
                             "-metadata", f"comment={summary}"])
        ffmpeg("-f", "concat", "-safe", "1", "-i", str(playlist), "-c", "copy",
               "-id3v2_version", "4", *metadata, "-f", "mp3", str(temp))
        temp.replace(output)
    finally:
        temp.unlink(missing_ok=True)
        playlist.unlink(missing_ok=True)


class Library:
    def __init__(self, root: Path, show: str) -> None:
        self.root = root
        self.output = root / show
        self.work = root / ".ohdio" / show
        self.work.mkdir(parents=True, exist_ok=True)
        self.index = self.work / "index.json"
        self.has_index = self.index.exists()
        self.state: State = (json.loads(self.index.read_text(encoding="utf-8"))
                             if self.has_index else {"floor": "", "entries": {}})
        now = datetime.now(timezone.utc)
        migrated = False
        for entry in self.state["entries"].values():
            if "title_until" not in entry or "title_started" in entry:
                continue
            start = datetime.fromisoformat(entry["title_until"]) - timedelta(hours=6)
            until = start + timedelta(days=7)
            entry["title_started"] = start.isoformat()
            entry["title_until"] = until.isoformat()
            if now <= until and "title_next" not in entry:
                entry["title_next"] = now.isoformat()
            migrated = True
        if migrated:
            self.save()

    def set_show_title(self, title: str) -> None:
        name = unicodedata.normalize("NFC", re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", title)).strip(" .")
        if not name or name in {".ohdio", ".ohdio.lock"}:
            raise ValueError(f"Nom d'émission invalide : {title!r}")
        matches = [path for path in self.root.iterdir()
                   if unicodedata.normalize("NFC", path.name) == name]
        if len(matches) > 1:
            raise ValueError(f"Plusieurs dossiers correspondent à {name!r}")
        self.output = matches[0] if matches else self.root / name
        self.output.mkdir(parents=True, exist_ok=True)

    def require_index(self) -> None:
        if self.has_index:
            try:
                self.index.stat()
            except FileNotFoundError as error:
                raise FileNotFoundError(
                    f"Index {self.index} introuvable : vérifier le montage de la bibliothèque"
                ) from error

    def save(self) -> None:
        self.require_index()
        temp = self.index.with_suffix(".tmp")
        temp.write_text(json.dumps(self.state), encoding="utf-8")
        temp.replace(self.index)
        self.has_index = True

    def prune(self, now: datetime) -> None:
        self.require_index()
        if not self.has_index:
            return
        if not self.state["entries"] and "retained_since" not in self.state:
            return
        cutoff = months_ago(now, 2).date().isoformat()
        cutoff = max(cutoff, self.state.get("retained_since", cutoff))
        entries = self.state["entries"]
        expired = {
            key for key, entry in entries.items()
            if entry["complete"] and entry["date"] < cutoff
            and not ("title_next" in entry and "title_until" in entry
                     and now <= datetime.fromisoformat(entry["title_until"]))
        }
        if expired or self.state.get("retained_since") != cutoff:
            old_cutoff = self.state.get("retained_since")
            self.state["entries"] = {key: entry for key, entry in entries.items() if key not in expired}
            self.state["retained_since"] = cutoff
            try:
                self.save()
            except (OSError, TypeError, ValueError):
                self.state["entries"] = entries
                if old_cutoff is None:
                    self.state.pop("retained_since", None)
                else:
                    self.state["retained_since"] = old_cutoff
                raise

    def record(self, episode: Episode, date: str, media: list[str], complete: bool,
               filename: str, summary: str | None = None) -> None:
        entry = self.state["entries"].get(episode.id)
        if entry is None:
            now = datetime.now(timezone.utc)
            entry = {"date": date, "media": media, "complete": complete,
                     "filename": filename, "title": episode.title,
                     "summary": episode.summary if summary is None else summary,
                     "title_started": now.isoformat(),
                     "title_next": (now + timedelta(minutes=5)).isoformat(),
                     "title_until": (now + timedelta(days=7)).isoformat()}
        else:
            entry.update(date=date, media=media, complete=complete, filename=filename)
            if summary is not None:
                entry["title"] = episode.title
                entry["summary"] = summary
        self.state["entries"][episode.id] = entry
        self.save()

    def next_title_check(self, now: datetime) -> datetime | None:
        checks = [datetime.fromisoformat(entry["title_next"])
                  for entry in self.state["entries"].values()
                  if "title_next" in entry and "title_until" in entry
                  and now <= datetime.fromisoformat(entry["title_until"])]
        return min(checks, default=None)

    def refresh_titles(self, items: list[Episode] | None, now: datetime) -> None:
        self.require_index()
        episodes = {episode.id: episode for episode in items or [] if not episode.replay}
        for episode_id, entry in self.state["entries"].items():
            if "title_next" not in entry or "title_until" not in entry:
                continue
            due = datetime.fromisoformat(entry["title_next"])
            until = datetime.fromisoformat(entry["title_until"])
            if now > until or now < due:
                continue
            start = datetime.fromisoformat(entry["title_started"])
            elapsed = now.astimezone(timezone.utc) - start.astimezone(timezone.utc)
            if elapsed < timedelta(hours=1):
                interval = timedelta(minutes=5)
            elif elapsed < timedelta(hours=6):
                interval = timedelta(minutes=15)
            elif elapsed < timedelta(days=1):
                interval = timedelta(minutes=30)
            elif elapsed < timedelta(days=2):
                interval = timedelta(hours=1)
            else:
                interval = timedelta(days=1)
            entry["title_next"] = min(now.astimezone(timezone.utc) + interval, until).isoformat()
            if now >= until:
                del entry["title_next"]
            self.save()
            if items is None:
                continue
            episode = episodes.get(episode_id)
            if episode is None:
                logging.warning("Épisode %s absent de la page OHdio pendant le suivi du titre", episode_id)
                continue
            if (episode.title == entry.get("title")
                    and (not episode.summary or episode.summary == entry.get("summary", ""))):
                continue
            try:
                self.update_metadata(episode, entry)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                logging.warning("Épisode %s : mise à jour des métadonnées impossible : %s",
                                episode_id, error)

    def verify_latest(self, episode: Episode) -> None:
        self.require_index()
        entry = self.state["entries"].get(episode.id)
        if entry is None:
            return
        if episode.aired < months_ago(datetime.now(TORONTO), 1):
            return
        self.set_show_title(episode.show_title)
        filename = entry.get("filename", f'{entry["date"]}-{episode.id}.mp3')
        if Path(filename).name != filename or "\\" in filename:
            raise ValueError(f"Nom de fichier indexé invalide : {filename!r}")
        if not (self.output / filename).is_file():
            raise FileNotFoundError(f"Épisode {episode.id} : fichier introuvable : {self.output / filename}")
        if (episode.title != entry.get("title")
                or (episode.summary and episode.summary != entry.get("summary", ""))):
            self.update_metadata(episode, entry)

    def restore_missing(self, episode: Episode, now: datetime, hour: str, expected: int) -> bool:
        self.require_index()
        entry = self.state["entries"].get(episode.id)
        if (episode.replay or entry is None or not entry["complete"]
                or episode.aired < months_ago(now, 1)):
            return True
        self.set_show_title(episode.show_title)
        filename = entry.get("filename", f'{entry["date"]}-{episode.id}.mp3')
        if Path(filename).name != filename or "\\" in filename:
            raise ValueError(f"Nom de fichier indexé invalide : {filename!r}")
        if (self.output / filename).is_file():
            return True
        return self.publish(episode, entry["date"], hour, expected)

    def update_metadata(self, episode: Episode, entry: Entry) -> None:
        self.set_show_title(episode.show_title)
        filename = entry.get("filename", f'{entry["date"]}-{episode.id}.mp3')
        if Path(filename).name != filename or "\\" in filename:
            raise ValueError(f"Nom de fichier indexé invalide : {filename!r}")
        source = self.output / filename
        destination = (source if not entry["complete"] or len(entry["media"]) > 1
                       else self.output / episode_filename(entry["date"], episode.title))
        temp = source.with_name(f".{source.stem}.tmp")
        summary = episode.summary or entry.get("summary", "")
        same_file = destination == source
        if not same_file and destination.exists() and source.samefile(destination):
            same_file = True
        try:
            metadata = ["-metadata", f"title={episode.title}"]
            if summary:
                metadata.extend(["-metadata", f"description={summary}",
                                 "-metadata", f"comment={summary}"])
            ffmpeg("-i", str(source), "-map", "0", "-map_metadata", "0", "-c", "copy",
                   "-id3v2_version", "4", *metadata, "-f", "mp3", str(temp))
            if not same_file:
                with destination.open("xb"):
                    pass
                old_title = entry.get("title")
                old_summary = entry.get("summary")
                try:
                    temp.replace(destination)
                    entry["filename"] = destination.name
                    entry["title"] = episode.title
                    entry["summary"] = summary
                    self.save()
                except (OSError, ValueError):
                    entry["filename"] = filename
                    if old_title is None:
                        entry.pop("title", None)
                    else:
                        entry["title"] = old_title
                    if old_summary is None:
                        entry.pop("summary", None)
                    else:
                        entry["summary"] = old_summary
                    destination.unlink(missing_ok=True)
                    raise
                source.unlink()
            else:
                temp.replace(source)
                if destination != source:
                    staging = self.work / f".title-{episode.id}.tmp"
                    with staging.open("xb"):
                        pass
                    moved = False
                    try:
                        source.replace(staging)
                        moved = True
                        try:
                            with destination.open("xb"):
                                pass
                        except OSError:
                            logging.error("Épisode %s : fichier conservé dans %s", episode.id, staging)
                            raise
                        try:
                            staging.replace(destination)
                        except OSError:
                            destination.unlink(missing_ok=True)
                            staging.replace(source)
                            raise
                    except OSError:
                        if not moved:
                            staging.unlink(missing_ok=True)
                        raise
                    entry["filename"] = destination.name
                entry["title"] = episode.title
                entry["summary"] = summary
                self.save()
        finally:
            temp.unlink(missing_ok=True)
        logging.info("Épisode %s : métadonnées mises à jour", episode.id)

    def publish(self, episode: Episode, date: str, hour: str, expected: int) -> bool:
        self.require_index()
        entries = self.state["entries"]
        entry = entries.get(episode.id)
        if episode.replay:
            return True
        if entry is None and date < self.state.get("retained_since", ""):
            return True
        self.set_show_title(episode.show_title)
        if any(set(episode.media).intersection(other["media"])
               for key, other in entries.items() if key != episode.id):
            logging.info("Épisode %s ignoré : média déjà publié", episode.id)
            return True

        if entry:
            date = entry["date"]
        filename = entry.get("filename") if entry else None
        if filename is not None and (Path(filename).name != filename or "\\" in filename):
            raise ValueError(f"Nom de fichier indexé invalide : {filename!r}")
        old = self.output / f"{date}-{episode.id}.mp3"
        if entry and filename is None and (entry["complete"] or old.is_file()):
            filename = old.name
        missing = False
        if entry and entry["complete"]:
            if episode.aired < months_ago(datetime.now(TORONTO), 1):
                return True
            published = self.output / filename if filename is not None else old
            if not published.is_file():
                if not self.has_index:
                    raise FileNotFoundError(f"Index {self.index} introuvable : vérifier le montage")
                if published.exists():
                    raise FileExistsError(f"Publication refusée : {published} n'est pas un fichier")
                missing = True
                logging.info("Épisode %s : fichier manquant, retéléchargement", episode.id)
        if filename is None:
            filename = episode_filename(date, episode.title)
            output = self.output / filename
            if output.exists():
                raise FileExistsError(f"Publication refusée : {output} existe déjà sans index")
        output = self.output / filename
        if not entry and output.exists():
            raise FileExistsError(f"Publication refusée : {output} existe déjà sans index")
        previous = entry["media"] if entry and output.is_file() else []
        if entry and entry["complete"] and output.is_file() and list(episode.media) == previous:
            return True
        if previous and tuple(previous) != episode.media[:len(previous)]:
            logging.warning("Épisode %s : liste audio incomplète ou modifiée, fichier conservé", episode.id)
            return False

        if missing and entry:
            expected = max(expected, len(entry["media"]))
        if len(episode.media) < expected or not episode.media:
            logging.info("Épisode %s en attente : %d/%d segment(s) annoncé(s)",
                         episode.id, len(episode.media), expected)
            return False
        if len(episode.media) > 1:
            for mid in episode.media:
                if not (self.work / f"{mid}.mp3").is_file() and manifest(mid) is None:
                    logging.info("Épisode %s en attente : média %s pas encore accessible",
                                 episode.id, mid)
                    return False

        summary = episode.summary or (entry.get("summary", "") if entry else "")
        ready: list[str] = []
        for mid in episode.media:
            path = self.work / f"{mid}.mp3"
            if not path.is_file():
                try:
                    logging.info("Téléchargement du média %s — %s : %s",
                                 mid, episode.show_title, episode.title)
                    if not fetch(mid, path):
                        return False
                except (OSError, ValueError, subprocess.SubprocessError) as error:
                    logging.warning("Média %s indisponible : %s", mid, error)
                    return False
            ready.append(mid)

        if missing or ready != previous:
            self.require_index()
            if missing and output.exists():
                raise FileExistsError(f"Publication refusée : {output} est réapparu pendant le téléchargement")
            publish_audio(output, self.work, episode, date, hour, ready, summary)
            logging.info("%s : complet (%d segment(s))", output, len(ready))

        self.record(episode, date, ready, True, filename,
                    summary if missing or ready != previous else None)
        for mid in ready:
            (self.work / f"{mid}.mp3").unlink(missing_ok=True)
        return True
