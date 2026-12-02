#!/usr/bin/env python3
# ============================================================
#  merge_photos.py - merge a Google Photos (Google Takeout) export
#  into a single folder, restoring dates, locations and
#  descriptions from the .json files into the photos and videos.
#
#  HOW TO RUN (from a terminal):
#
#     python3 merge_photos.py
#
#  or, after making it executable once with
#     chmod +x merge_photos.py
#  simply:
#     ./merge_photos.py
#
#  It must be run from a terminal, because it asks questions.
#
#  No extra Python packages are needed. It uses exiftool: if the
#  installed version is missing or too old, the script offers to
#  download it into ~/.local/share/ (or, when run with the Python of
#  a virtual environment, into that environment's share/ folder).
# ============================================================
#
# What it does, in three phases. The original files are never touched.
#
#  1. COPY       Copies every subfolder of the export ("Photos from 2023",
#     AND NAMES  album folders...) into the destination folder, and meanwhile:
#                  - removes from file names everything between the first
#                    and the last dot
#                    (..._com.example.app.jpg -> ..._com.jpg)
#                  - gives every .json the same name as its photo
#                    (IMG_1.jpg + IMG_1.jpg.supplemental-metadata.json
#                     -> IMG_1.jpg + IMG_1.json)
#                  - if two files would end up with the same name in the
#                    same folder, the second one becomes name_1
#
#  2. METADATA   For every photo or video of the copy, finds its .json and
#                compares date, location and description:
#                  - equal                 -> the photo's values are kept
#                  - missing in the photo  -> taken from the .json
#                  - different             -> it stops and asks what to do
#                The time zone comes from the coordinates (of the photo or
#                of the .json); without coordinates DEFAULT_TIMEZONE is used.
#                The .json files merged successfully are deleted from the copy.
#
#  3. MERGE      Moves all files into the main folder and tells you whether
#                it found duplicates. Files whose name is already taken go
#                to "Duplicate names":
#                  1 - Identical                    same name and content
#                  2 - Same name, different content
#                  3 - Older metadata               .json without a photo with
#                                                   the same date and place as
#                                                   another one
#                Remaining .json files always move together with their photo,
#                keeping the same name. If there are duplicates it stops so
#                you can check them and, if you want, brings them back into
#                the main folder with a new name.
#
# At startup it asks what to do, so the work can be split into sessions:
#   Enter or 1_  all phases           1  phase 1 only
#   2_           phase 2 onwards      2  phase 2 only
#   3_           phase 3              3  phase 3 only
# (the number is the phase; with _ it also runs the following ones)
#   ?            check a folder: tells what has already been done and
#                suggests the possible phases (2, 2_, 3...)
# At the end of phases 1 and 2 it pauses: you can check the result and
# decide whether to go on or stop there. What has been done is stored in
# the "_session.json" file of the working folder, which is deleted when
# the work is finished.
#
# All the details go to "_report.txt" in the destination folder.

# ========================= SETTINGS =========================

DEFAULT_TIMEZONE = ""                   # used when there are no coordinates; empty = this
                                        # computer's time zone (e.g. "Europe/London")
DESTINATION_NAME = "All Photos"         # folder suggested on the Desktop
DATE_TOLERANCE_SECONDS = 60             # below this difference two dates are "equal"
POSITION_TOLERANCE_METERS = 100         # below this distance two positions are "equal"
USE_DATE_IN_NAME = True                 # if the date and time in the file name (e.g.
                                        # IMG_20230615_143000.jpg) match those of the photo
                                        # or of the .json (double check), the date in the name
                                        # is used without asking. WhatsApp files are excluded:
                                        # the date in their name is the date they were shared
PHOTO_EXTENSIONS = (".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp")
VIDEO_EXTENSIONS = (".mp4", ".mov", ".m4v", ".3gp")
EDITED_SUFFIXES = (                     # suffix Google adds to edited copies, which have no
    "-edited",                          # .json of their own; it depends on the language of
    "-modificato",                      # the Google account
    "-bearbeitet",
    "-modifié",
)
SHORTEN_NAMES = True                    # removes everything between the first and last dot:
                                        # ..._com.example.app.jpg -> ..._com.jpg
PAUSE_BETWEEN_PHASES = True             # at the end of each phase, stop and ask to continue
EXIFTOOL_VERSION = "13.50"              # downloaded only if the installed one is too old
REPORT_NAME = "_report.txt"
SESSION_NAME = "_session.json"          # remembers the completed phases between sessions
DUPLICATES_FOLDER = "Duplicate names"

# ============================================================

import filecmp
import glob
import html
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:
    sys.exit("Python 3.9 or newer is required.")


def system_timezone():
    """Name of this computer's time zone (e.g. "Europe/London"), "UTC" if unknown."""
    candidates = []
    if os.environ.get("TZ"):
        candidates.append(os.environ["TZ"].lstrip(":"))
    try:
        with open("/etc/timezone", encoding="utf-8") as f:
            candidates.append(f.read().strip())
    except OSError:
        pass
    target = os.path.realpath("/etc/localtime")
    if "zoneinfo/" in target:
        candidates.append(target.split("zoneinfo/", 1)[1])
    for c in candidates:
        try:
            ZoneInfo(c)
            return c
        except Exception:
            continue
    return "UTC"


DEFAULT_TZ = DEFAULT_TIMEZONE or system_timezone()
try:
    ZoneInfo(DEFAULT_TZ)
except Exception:
    sys.exit(f"Invalid DEFAULT_TIMEZONE: {DEFAULT_TZ}")

UTC = timezone.utc
state = {"phase": 0, "writing": False}


# ========================= Utilities =========================

def enable_completion():
    """Tab key completes paths."""
    try:
        import readline

        def complete(text, n):
            items = glob.glob(glob.escape(os.path.expanduser(text)) + "*")
            items = [i + "/" if os.path.isdir(i) else i for i in sorted(items)]
            return items[n] if n < len(items) else None

        readline.set_completer_delims("\t\n")
        readline.parse_and_bind("tab: complete")
        readline.set_completer(complete)
    except Exception:
        pass


def clean_path(p):
    """Removes spaces and quotes (added when dragging a folder) and expands ~."""
    p = p.strip()
    if len(p) >= 2 and p[0] == p[-1] and p[0] in "'\"":
        p = p[1:-1]
    return os.path.expanduser(p)


def yes_no(question, default=True):
    r = input(question + (" [Y/n] " if default else " [y/N] ")).strip().lower()
    if not r:
        return default
    return r[0] == "y"


def title(text):
    print("\n" + "=" * 64)
    print(" " + text)
    print("=" * 64)


def plural(n, word):
    """plural(1, "file") -> "1 file", plural(3, "file") -> "3 files"."""
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def size_text(b):
    return f"{b / 1e9:.1f} GB" if b >= 1e9 else f"{b / 1e6:.0f} MB"


def num(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


RE_DATE = re.compile(r"^(\d{4}):(\d{2}):(\d{2}) (\d{2}):(\d{2}):(\d{2})")
RE_OFFSET = re.compile(r"([+-])(\d{2}):?(\d{2})$")


def read_date(s):
    """'2023:07:10 14:00:00' -> datetime without time zone (None if missing or fake)."""
    if not isinstance(s, str):
        return None
    m = RE_DATE.match(s.strip())
    if not m:
        return None
    y, mo, d, h, mi, se = map(int, m.groups())
    if y < 1971:            # 0000:00:00 or the "zero" date of videos (1904)
        return None
    try:
        return datetime(y, mo, d, h, mi, se)
    except ValueError:
        return None


def read_offset(s):
    """'+02:00' (also at the end of a date) -> timedelta, None if missing."""
    if not isinstance(s, str):
        return None
    s = s.strip()
    if s.endswith("Z"):
        return timedelta(0)
    m = RE_OFFSET.search(s)
    if not m or len(s) < 5:
        return None
    sign = 1 if m.group(1) == "+" else -1
    return sign * timedelta(hours=int(m.group(2)), minutes=int(m.group(3)))


RE_NAME_DATE = re.compile(r"(?<!\d)((?:19|20)\d{2})(\d{2})(\d{2})[_\-. ]?(\d{2})(\d{2})(\d{2})")


def date_from_name(name):
    """IMG_20230615_143000.jpg -> 2023-06-15 14:30:00 (None if the name has no date and time)."""
    m = RE_NAME_DATE.search(name)
    if not m:
        return None
    try:
        return datetime(*map(int, m.groups()))
    except ValueError:
        return None


RE_WHATSAPP = re.compile(r"-WA\d+|^WhatsApp ", re.IGNORECASE)


def is_whatsapp(name):
    """IMG-20230615-WA0001.jpg, VID-...-WA0001.mp4, "WhatsApp Image ...": the name is not reliable."""
    return bool(RE_WHATSAPP.search(name))


def timezone_suspect(diff):
    """True if the difference is a whole number of hours (or half hours): typical of a wrong time zone."""
    rest = abs(diff) % 1800
    return (abs(diff) > DATE_TOLERANCE_SECONDS and abs(diff) <= 14 * 3600 + DATE_TOLERANCE_SECONDS
            and min(rest, 1800 - rest) <= DATE_TOLERANCE_SECONDS)


def fmt_offset(td):
    total = int(td.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    return f"{sign}{total // 3600:02d}:{(total % 3600) // 60:02d}"


def fmt_exif(dt):
    return dt.strftime("%Y:%m:%d %H:%M:%S")


def fmt_human(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def to_local(dt_utc, tz):
    return dt_utc.astimezone(ZoneInfo(tz))


def from_local(dt_naive, tz):
    return dt_naive.replace(tzinfo=ZoneInfo(tz)).astimezone(UTC)


def duration(sec):
    sec = int(round(abs(sec)))
    d, r = divmod(sec, 86400)
    h, r = divmod(r, 3600)
    m, s = divmod(r, 60)
    parts = []
    if d:
        parts.append(f"{d} day{'' if d == 1 else 's'}")
    if h:
        parts.append(f"{h} hour{'' if h == 1 else 's'}")
    if m:
        parts.append(f"{m} min")
    if s and not d:
        parts.append(f"{s} s")
    return " ".join(parts) or "0 s"


def distance_m(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * 6371000 * math.asin(math.sqrt(min(1.0, h)))


def fmt_distance(m):
    return f"{m:.0f} m" if m < 1000 else f"{m / 1000:.1f} km"


def fmt_pos(p):
    s = f"{p[0]:.6f}, {p[1]:.6f}"
    if p[2]:
        s += f"  (altitude {p[2]:.0f} m)"
    return s


def map_link(p):
    return f"https://www.openstreetmap.org/?mlat={p[0]:.6f}&mlon={p[1]:.6f}#map=15/{p[0]:.5f}/{p[1]:.5f}"


def free_name(folder, name):
    """name.jpg, then name_1.jpg, name_2.jpg... until a free one is found."""
    base, ext = os.path.splitext(name)
    if not base:                       # files like ".hidden"
        base, ext = name, ""
    candidate, n = os.path.join(folder, name), 1
    while os.path.lexists(candidate):
        candidate = os.path.join(folder, f"{base}_{n}{ext}")
        n += 1
    return candidate


def open_in_viewer(path):
    try:
        subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        print("  Cannot open it.")


class Report:
    def __init__(self, path):
        self.path = path
        self.lines = []

    def section(self, text):
        self.lines += ["", "=" * 64, text, "=" * 64]

    def add(self, *lines):
        self.lines.extend(lines)

    def load(self):
        """Continues an existing report (previous session)."""
        try:
            with open(self.path, encoding="utf-8") as f:
                self.lines = f.read().rstrip("\n").split("\n")
        except OSError:
            self.lines = []

    def save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                f.write("\n".join(self.lines) + "\n")
        except OSError:
            pass


# ========================= exiftool =========================

class ExifTool:
    """A single exiftool kept open: much faster than starting it for every photo."""

    def __init__(self, command):
        fd, self.err_path = tempfile.mkstemp(prefix="exiftool_", suffix=".log")
        os.close(fd)
        self.err_w = open(self.err_path, "a", encoding="utf-8")
        self.err_r = open(self.err_path, "r", encoding="utf-8", errors="replace")
        self.p = subprocess.Popen(
            command + ["-stay_open", "True", "-@", "-"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.err_w,
            text=True, encoding="utf-8", errors="replace")

    def run(self, arguments):
        self.p.stdin.write("\n".join(arguments) + "\n-execute\n")
        self.p.stdin.flush()
        lines = []
        while True:
            r = self.p.stdout.readline()
            if not r:
                raise RuntimeError("exiftool closed unexpectedly")
            if r.rstrip("\r\n") == "{ready}":
                break
            lines.append(r)
        return "".join(lines), self.err_r.read()

    def close(self):
        try:
            self.p.stdin.write("-stay_open\nFalse\n")
            self.p.stdin.flush()
            self.p.wait(timeout=10)
        except Exception:
            self.p.kill()
        self.err_w.close()
        self.err_r.close()
        try:
            os.remove(self.err_path)
        except OSError:
            pass


def has_geolocation(command):
    try:
        r = subprocess.run(command + ["-api", "geolocation=51.5074,-0.1278", "-j", "-GeolocationTimeZone"],
                           capture_output=True, text=True, timeout=120)
        return "Europe/London" in r.stdout
    except Exception:
        return False


def download_exiftool(base_folder):
    url = f"https://github.com/exiftool/exiftool/archive/refs/tags/{EXIFTOOL_VERSION}.tar.gz"
    root = f"exiftool-{EXIFTOOL_VERSION}/"
    print(f"Downloading {url} ...")
    os.makedirs(base_folder, exist_ok=True)
    with tempfile.TemporaryFile() as tmp:
        with urllib.request.urlopen(url, timeout=120) as r:
            shutil.copyfileobj(r, tmp)
        tmp.seek(0)
        with tarfile.open(fileobj=tmp, mode="r:gz") as tar:
            members = [m for m in tar.getmembers()
                       if m.name == root + "exiftool" or m.name.startswith(root + "lib/")]
            if hasattr(tarfile, "data_filter"):
                tar.extractall(base_folder, members=members, filter="data")
            else:
                tar.extractall(base_folder, members=members)


def prepare_exiftool():
    """Returns (command, geolocation_available)."""
    # Run with the Python of a virtual environment: exiftool goes inside the environment
    in_venv = sys.prefix != sys.base_prefix
    if in_venv:
        base = os.path.join(sys.prefix, "share")
        where = f"into the virtual environment\n({base})"
    else:
        base = os.path.expanduser("~/.local/share")
        where = f"into your home folder\n({base})"
    downloaded = os.path.join(base, f"exiftool-{EXIFTOOL_VERSION}", "exiftool")
    system = shutil.which("exiftool")

    own = [["perl", downloaded]] if os.path.isfile(downloaded) else []
    from_system = [[system]] if system else []
    # In a virtual environment its own copy comes first, otherwise the system one
    for command in (own + from_system if in_venv else from_system + own):
        if has_geolocation(command):
            return command, True

    print()
    if system:
        print("The installed exiftool cannot find the time zone from coordinates")
        print("(version 12.78 or newer is needed).")
    else:
        print("exiftool is not installed.")
    if yes_no(f"Download exiftool {EXIFTOOL_VERSION} (about 8 MB) {where}?\n"
              f"No password needed, the system is not modified."):
        try:
            download_exiftool(base)
            if has_geolocation(["perl", downloaded]):
                print("Done.")
                return ["perl", downloaded], True
            print("Download completed, but exiftool does not work as expected.")
        except Exception as e:
            print(f"Download failed: {e}")

    if system:
        print(f"Continuing with the installed exiftool: the time zone will always be {DEFAULT_TZ}.")
        return [system], False
    sys.exit("Install exiftool, e.g. on Debian/Ubuntu:  sudo apt install libimage-exiftool-perl")


# ===================== Google .json files =====================

RE_DUPLICATE = re.compile(r"^(.*)\((\d+)\)(\.[^.]*)$")


def find_json(name, jsons):
    """Finds the .json of a file, also with truncated names or with (1), (2)..."""

    def attempt(media_name, dup):
        full = media_name + ".supplemental-metadata"
        for c in (full + dup + ".json", media_name + dup + ".json"):
            if c in jsons:
                return c
        best = None
        for j in jsons:
            s = j[:-5]
            if dup:
                if not s.endswith(dup):
                    continue
                s = s[:-len(dup)]
            # name truncated by Google: it is the beginning of "name.supplemental-metadata"
            ok = len(s) >= len(media_name) and full.startswith(s)
            # very long names: Google also cuts the photo name, at 46 characters
            ok = ok or (len(full) > 46 and s == full[:46])
            if ok and (best is None or len(s) > len(best[0])):
                best = (s, j)
        return best[1] if best else None

    attempts = [(name, "")]
    m = RE_DUPLICATE.match(name)
    if m:
        attempts.append((m.group(1) + m.group(3), f"({m.group(2)})"))
    stem, ext = os.path.splitext(name)
    for suffix in EDITED_SUFFIXES:
        if stem.lower().endswith(suffix):
            attempts.append((stem[:-len(suffix)] + ext, ""))
    for media_name, dup in attempts:
        j = attempt(media_name, dup)
        if j:
            return j
    return None


def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def read_json(path):
    """Date (UTC), position and description from a Google Photos .json."""
    d = load_json(path)
    if d is None:
        return None
    ts = num((d.get("photoTakenTime") or {}).get("timestamp"))
    date = datetime.fromtimestamp(ts, UTC) if ts and ts > 0 else None
    pos = None
    for key in ("geoData", "geoDataExif"):
        g = d.get(key) or {}
        lat, lon = num(g.get("latitude")), num(g.get("longitude"))
        if lat is not None and lon is not None and not (lat == 0 and lon == 0):
            pos = (lat, lon, num(g.get("altitude")) or None)
            break
    descr = d.get("description")
    descr = descr.strip() if isinstance(descr, str) else ""
    return {"date": date, "pos": pos, "description": descr}


def json_comparison(path):
    """For phase 3: key (date taken + place) and modification date of a .json."""
    d = load_json(path)
    if d is None:
        return None
    try:
        taken = num(d["photoTakenTime"]["timestamp"])
    except (KeyError, TypeError):
        return None
    if not taken:
        return None
    place = "no place"
    for key in ("geoData", "geoDataExif"):
        g = d.get(key) or {}
        lat, lon = num(g.get("latitude")) or 0, num(g.get("longitude")) or 0
        if lat or lon:
            place = f"{lat:.6f},{lon:.6f}"
            break
    recent = (num((d.get("modificationTime") or {}).get("timestamp"))
              or num((d.get("creationTime") or {}).get("timestamp"))
              or os.path.getmtime(path))
    return {"key": f"{int(taken)}|{place}", "recent": recent,
            "taken": fmt_human(datetime.fromtimestamp(taken)), "place": place,
            "recent_text": fmt_human(datetime.fromtimestamp(recent))}


# ===================== PHASE 1: COPY =====================

RE_TAIL = re.compile("(?:" + "|".join(re.escape(s) for s in EDITED_SUFFIXES) + r")?(?:\(\d+\))?$",
                     re.IGNORECASE)


def shortened_name(name):
    """Removes everything between the first and the last dot, keeping the edited-copy suffix
    and "(1)". Returns the name unchanged if there is nothing to remove or it must be kept."""
    if not SHORTEN_NAMES or name.startswith(".") or name.count(".") < 2:
        return name
    first, last = name.index("."), name.rindex(".")
    middle = name[first:last]
    if re.fullmatch(r"[\d.]+", middle):      # digits only: probably a time (14.46.56)
        return name
    return name[:first] + RE_TAIL.search(middle).group(0) + name[last:]


def prepare_copy(src, dest):
    """Prepares the copy: shortened names, and every .json with the same name as its photo
    (IMG_1.jpg -> IMG_1.json). Returns (copies, total bytes, photo->json pairing in the
    copy, shortened names, names made unique)."""
    copies, pairing, shortened, made_unique = [], {}, [], []
    for d in sorted(os.listdir(src)):
        top_folder = os.path.join(src, d)
        if not os.path.isdir(top_folder):
            continue
        for folder, subfolders, files in os.walk(top_folder):
            subfolders.sort()
            dest_folder = os.path.join(dest, os.path.relpath(folder, src))
            jsons = {f for f in files if f.lower().endswith(".json")}
            others = sorted(f for f in files if not f.lower().endswith(".json"))
            taken_names, json_stems, used_jsons = set(), set(), set()

            for f in others:
                j = find_json(f, jsons)          # pairing done with the original names
                name = shortened_name(f)
                base, ext = os.path.splitext(name)
                candidate, n = name, 1
                # The name must be free; if it has a .json, "name.json" must be free too
                while candidate in taken_names or (j and os.path.splitext(candidate)[0] in json_stems):
                    candidate = f"{base}_{n}{ext}"
                    n += 1
                taken_names.add(candidate)
                rel = os.path.relpath(os.path.join(folder, f), src)
                if name != f:
                    shortened.append(f"{rel}  ->  {candidate}")
                elif candidate != f:
                    made_unique.append(f"{rel}  ->  {candidate}")
                copies.append((os.path.join(folder, f), os.path.join(dest_folder, candidate)))
                if j:
                    stem = os.path.splitext(candidate)[0]
                    json_stems.add(stem)
                    taken_names.add(stem + ".json")
                    pairing[os.path.join(dest_folder, candidate)] = os.path.join(dest_folder, stem + ".json")
                    copies.append((os.path.join(folder, j), os.path.join(dest_folder, stem + ".json")))
                    used_jsons.add(j)

            # .json without a photo (e.g. album metadata): same name, if free
            for j in sorted(jsons - used_jsons):
                base, ext = os.path.splitext(j)
                candidate, n = j, 1
                while candidate in taken_names:
                    candidate = f"{base}_{n}{ext}"
                    n += 1
                taken_names.add(candidate)
                copies.append((os.path.join(folder, j), os.path.join(dest_folder, candidate)))
    total = sum(os.path.getsize(s_) for s_, _ in copies)
    return copies, total, pairing, shortened, made_unique


def phase_copy(copies, total, pairing, shortened, made_unique, report):
    title("PHASE 1 of 3 - COPY AND NAMES")
    copied = 0
    for i, (s, t) in enumerate(copies, 1):
        os.makedirs(os.path.dirname(t), exist_ok=True)
        shutil.copy2(s, t)
        copied += os.path.getsize(t)
        if i % 20 == 0 or i == len(copies):
            perc = 100 * copied / total if total else 100
            print(f"\r  {i}/{len(copies)} files copied ({size_text(copied)}, {perc:.0f}%)",
                  end="", flush=True)
    print()
    print(f"  Shortened names:                       {len(shortened)}")
    print(f"  .json renamed like their photo:        {len(pairing)}")
    print(f"  Names made unique (_1, _2...):         {len(made_unique)}")
    report.section("PHASE 1 - COPY AND NAMES")
    report.add(f"Copied {plural(len(copies), 'file')} ({size_text(total)}).",
               f"Every .json took the name of its photo (IMG_1.jpg -> IMG_1.json): {len(pairing)}.",
               "", f"--- Shortened names ({len(shortened)}) ---", *shortened,
               "", f"--- Names made unique to avoid duplicates in the same folder ({len(made_unique)}) ---",
               *made_unique)
    report.save()


# ===================== PHASE 2: METADATA =====================

READ_TAGS = ["-DateTimeOriginal", "-CreateDate", "-OffsetTimeOriginal", "-OffsetTime",
             "-CreationDate", "-GPSLatitude", "-GPSLongitude", "-GPSAltitude",
             "-ImageDescription", "-Description"]

automatic_choices = {"date": None, "location": None}
remembered_choices = {}        # identical conflicts (e.g. the same photo in two albums)
conflicts_shown = [0]


def ask(kind, signature, path, rel, lines):
    """Asks how to solve a conflict. Returns "p" (keep the photo) or "m" (use the metadata)."""
    if automatic_choices[kind]:
        return automatic_choices[kind]
    if signature in remembered_choices:
        return remembered_choices[signature]
    conflicts_shown[0] += 1
    print("\n" + "-" * 64)
    print(f"CONFLICT #{conflicts_shown[0]} ({kind.upper()}): {rel}")
    for line in lines:
        print("  " + line)
    print()
    print("  p  = keep the photo's data")
    print("  m  = use the metadata (.json)")
    print(f"  pp = keep the photo, now and for all the next {kind} conflicts")
    print(f"  mm = use the metadata, now and for all the next {kind} conflicts")
    print("  v  = open the photo to look at it")
    while True:
        r = input("Choice: ").strip().lower()
        if r == "v":
            open_in_viewer(path)
        elif r in ("p", "m"):
            remembered_choices[signature] = r
            return r
        elif r in ("pp", "mm"):
            automatic_choices[kind] = r[0]
            return r[0]
        else:
            print("  Type p, m, pp, mm or v.")


def photo_position(info):
    lat, lon = num(info.get("Composite:GPSLatitude")), num(info.get("Composite:GPSLongitude"))
    if lat is None or lon is None or (lat == 0 and lon == 0):
        return None
    return (lat, lon, num(info.get("Composite:GPSAltitude")) or None)


def write_gps(changes, pos, video, replace):
    lat, lon, alt = pos
    if video:
        value = f"{lat:.7f}, {lon:.7f}" + (f", {alt:.1f}" if alt else "")
        changes["Keys:GPSCoordinates"] = value
        changes["UserData:GPSCoordinates"] = value
    else:
        changes["GPSLatitude"] = f"{lat:.7f}"
        changes["GPSLatitudeRef"] = f"{lat:.7f}"
        changes["GPSLongitude"] = f"{lon:.7f}"
        changes["GPSLongitudeRef"] = f"{lon:.7f}"
        if alt:
            changes["GPSAltitude"] = f"{abs(alt):.1f}"
            changes["GPSAltitudeRef"] = f"{alt:.1f}"
        elif replace:
            changes["GPSAltitude"] = ""
            changes["GPSAltitudeRef"] = ""


def write_video_date(changes, md, tz, info, replace):
    s = fmt_exif(md.astimezone(UTC))      # videos store the date in UTC
    for t in ("CreateDate", "ModifyDate", "TrackCreateDate", "TrackModifyDate",
              "MediaCreateDate", "MediaModifyDate"):
        changes["QuickTime:" + t] = s
    if replace and info.get("Keys:CreationDate"):
        loc = to_local(md, tz)
        changes["Keys:CreationDate"] = fmt_exif(loc) + fmt_offset(loc.utcoffset())


def date_conflict_lines(photo_shown, photo_desc, meta_loc, tz, diff, name_date=None, no_timezone=False):
    lines = [
        f"in the photo:     {fmt_human(photo_shown)}  ({photo_desc})",
        f"in the metadata:  {fmt_human(meta_loc)}  ({tz}, {fmt_offset(meta_loc.utcoffset())})",
    ]
    if name_date:
        lines.append(f"in the name:      {fmt_human(name_date)}  (date and time written in the file name)")
    lines.append(f"difference:       {duration(diff)} ({'photo is later' if diff > 0 else 'photo is earlier'})")
    if timezone_suspect(diff):
        if no_timezone:
            lines.append("note: a whole number of hours. Usually the photo's time is right: for photos")
            lines.append("      without a time zone Google often used the one of the upload day")
        else:
            lines.append("note: a whole number of hours, often just a different time zone")
    return lines


def evaluate(path, rel, info, js, video, geo):
    """Decides what to write into a file.
    Returns (changes, final_date_utc, notes, counters, keep_json)."""
    changes, notes, counters = {}, [], []

    # ---- LOCATION ----
    ppos = photo_position(info)
    mpos = js["pos"] if js else None
    final_pos = ppos
    if ppos and mpos:
        d = distance_m(ppos, mpos)
        if d <= POSITION_TOLERANCE_METERS:
            notes.append("same location: the photo's one was kept")
        else:
            signature = ("location", tuple(round(x or 0, 5) for x in ppos), tuple(round(x or 0, 5) for x in mpos))
            choice = ask("location", signature, path, rel, [
                f"in the photo:     {fmt_pos(ppos)}",
                f"                  {map_link(ppos)}",
                f"in the metadata:  {fmt_pos(mpos)}",
                f"                  {map_link(mpos)}",
                f"distance:         {fmt_distance(d)}",
            ])
            if choice == "m":
                write_gps(changes, mpos, video, replace=True)
                final_pos = mpos
                notes.append(f"CONFLICT location ({fmt_distance(d)}): the metadata's one was used")
                counters.append("location_conflict_m")
            else:
                notes.append(f"CONFLICT location ({fmt_distance(d)}): the photo's one was kept")
                counters.append("location_conflict_p")
    elif mpos:
        write_gps(changes, mpos, video, replace=False)
        final_pos = mpos
        notes.append("location added from the metadata")
        counters.append("location_added")

    # ---- TIME ZONE ----
    tz = geo(final_pos) if final_pos else None
    if tz:
        notes.append(f"time zone {tz} (from the coordinates)")
    else:
        tz = DEFAULT_TZ
        notes.append(f"time zone {tz} (default)")

    # ---- DATE ----
    md = js["date"] if js else None
    final_date = None
    TOL = DATE_TOLERANCE_SECONDS

    # Date and time written in the file name (e.g. IMG_20230615_143000.jpg): local time
    # (WhatsApp files are excluded: the date in their name is the date they were shared)
    file_name = os.path.basename(path)
    name_date = date_from_name(file_name) if USE_DATE_IN_NAME and not is_whatsapp(file_name) else None
    # Does the name match the .json? (double check name + metadata)
    name_matches_meta = bool(name_date and md and
                             abs((name_date - to_local(md, tz).replace(tzinfo=None)).total_seconds()) <= TOL)
    name_date_utc = from_local(name_date, tz) if name_date else None

    if video:
        # Keys:CreationDate (with time zone) or QuickTime:CreateDate (UTC)
        p_utc, p_alt, qt, desc = None, None, None, ""
        cd = info.get("Keys:CreationDate")
        if read_date(cd) and read_offset(cd) is not None:
            p_utc = (read_date(cd) - read_offset(cd)).replace(tzinfo=UTC)
            desc = "time zone written in the video"
        elif read_date(info.get("QuickTime:CreateDate")):
            qt = read_date(info.get("QuickTime:CreateDate"))
            p_utc = qt.replace(tzinfo=UTC)
            p_alt = from_local(qt, tz)   # some cameras write the local time
            desc = "stored in UTC"

        # Does the name match the video? (double check name + video)
        name_matches_video = None
        if name_date and p_utc:
            if abs((name_date - to_local(p_utc, tz).replace(tzinfo=None)).total_seconds()) <= TOL:
                name_matches_video = p_utc
            elif qt and abs((name_date - qt).total_seconds()) <= TOL:
                name_matches_video = p_alt

        if md and name_matches_video:
            final_date = name_matches_video
            if abs((name_matches_video - md).total_seconds()) <= TOL:
                notes.append("same date (also confirmed by the name): the video's one was kept")
            else:
                notes.append(f"date: the file name ({fmt_human(name_date)}) matches the video, the .json differed "
                             f"by {duration((name_matches_video - md).total_seconds())}: the video's one was kept")
                counters.append("name_confirms_photo")
        elif name_matches_meta:
            write_video_date(changes, name_date_utc, tz, info, replace=p_utc is not None)
            final_date = name_date_utc
            if p_utc:
                notes.append(f"date: the file name ({fmt_human(name_date)}) matches the .json and not the video "
                             f"({fmt_human(to_local(p_utc, tz))}): the name's one was used")
                counters.append("name_confirms_meta")
            else:
                notes.append(f"date added from the file name ({fmt_human(name_date)}), confirmed by the .json")
                counters.append("date_added")
        elif p_utc and md:
            diff = (p_utc - md).total_seconds()
            if abs(diff) <= TOL:
                final_date = p_utc
                notes.append("same date: the video's one was kept")
            elif p_alt and abs((p_alt - md).total_seconds()) <= TOL:
                final_date = p_alt
                notes.append("same date (the video stores it in local time): the video's one was kept")
            else:
                signature = ("date", p_utc.timestamp(), md.timestamp())
                choice = ask("date", signature, path, rel, date_conflict_lines(
                    to_local(p_utc, tz), desc, to_local(md, tz), tz, diff, name_date))
                if choice == "m":
                    write_video_date(changes, md, tz, info, replace=True)
                    final_date = md
                    notes.append(f"CONFLICT date ({duration(diff)}): the metadata's one was used")
                    counters.append("date_conflict_m")
                else:
                    final_date = p_utc
                    notes.append(f"CONFLICT date ({duration(diff)}): the video's one was kept")
                    counters.append("date_conflict_p")
        elif md:
            write_video_date(changes, md, tz, info, replace=False)
            final_date = md
            notes.append("date added from the metadata")
            counters.append("date_added")
        elif p_utc:
            final_date = p_utc

    else:
        dto_s = info.get("ExifIFD:DateTimeOriginal") or info.get("XMP-exif:DateTimeOriginal")
        cre_s = info.get("ExifIFD:CreateDate")
        p_naive = read_date(dto_s) or read_date(cre_s)
        missing_dto = read_date(dto_s) is None
        missing_cre = read_date(cre_s) is None
        p_off = read_offset(info.get("ExifIFD:OffsetTimeOriginal"))
        if p_off is None and dto_s:
            p_off = read_offset(dto_s)
        missing_off_t = read_offset(info.get("ExifIFD:OffsetTime")) is None

        p_utc, desc = None, ""
        if p_naive:
            if p_off is not None:
                p_utc = (p_naive - p_off).replace(tzinfo=UTC)
                desc = f"time zone {fmt_offset(p_off)} written in the photo"
            else:
                p_utc = from_local(p_naive, tz)
                desc = f"no time zone, read as {tz}"

        # Does the name match the photo? (double check name + photo)
        name_matches_photo = bool(name_date and p_naive and abs((name_date - p_naive).total_seconds()) <= TOL)

        def write_date(dt_utc, replace):
            loc = to_local(dt_utc, tz)
            s, off = fmt_exif(loc), fmt_offset(loc.utcoffset())
            if replace or missing_dto:
                changes["DateTimeOriginal"] = s
            if replace or missing_cre:
                changes["CreateDate"] = s
            if replace or p_off is None:
                changes["OffsetTimeOriginal"] = off
            if replace or missing_off_t:
                changes["OffsetTime"] = off

        def complete_photo_fields():
            """The photo's date is confirmed: fill in the missing fields."""
            if missing_dto:
                changes["DateTimeOriginal"] = fmt_exif(p_naive)
            if missing_cre:
                changes["CreateDate"] = fmt_exif(p_naive)
            if p_off is None:
                off = fmt_offset(p_naive.replace(tzinfo=ZoneInfo(tz)).utcoffset())
                changes["OffsetTimeOriginal"] = off
                if missing_off_t:
                    changes["OffsetTime"] = off
                notes.append(f"time zone added ({off})")
                counters.append("timezone_added")

        if md and name_matches_photo:
            final_date = p_utc
            diff = (p_utc - md).total_seconds()
            if abs(diff) <= TOL:
                notes.append("same date (also confirmed by the name): the photo's one was kept")
            else:
                notes.append(f"date: the file name ({fmt_human(name_date)}) matches the photo, the .json differed "
                             f"by {duration(diff)}: the photo's one was kept")
                counters.append("name_confirms_photo")
            complete_photo_fields()
        elif name_matches_meta:
            write_date(name_date_utc, replace=p_naive is not None)
            final_date = name_date_utc
            if p_naive:
                notes.append(f"date: the file name ({fmt_human(name_date)}) matches the .json and not the photo "
                             f"({fmt_human(p_naive)}): the name's one was used")
                counters.append("name_confirms_meta")
            else:
                notes.append(f"date added from the file name ({fmt_human(name_date)}), confirmed by the .json")
                counters.append("date_added")
        elif p_utc and md:
            diff = (p_utc - md).total_seconds()
            if abs(diff) <= TOL:
                final_date = p_utc
                notes.append("same date: the photo's one was kept")
                complete_photo_fields()
            else:
                signature = ("date", fmt_exif(p_naive), desc, md.timestamp())
                choice = ask("date", signature, path, rel, date_conflict_lines(
                    p_naive, desc, to_local(md, tz), tz, diff, name_date, no_timezone=p_off is None))
                if choice == "m":
                    write_date(md, replace=True)
                    final_date = md
                    notes.append(f"CONFLICT date ({duration(diff)}): the metadata's one was used")
                    counters.append("date_conflict_m")
                else:
                    final_date = p_utc
                    notes.append(f"CONFLICT date ({duration(diff)}): the photo's one was kept")
                    counters.append("date_conflict_p")
        elif md:
            write_date(md, replace=False)
            final_date = md
            notes.append("date added from the metadata")
            counters.append("date_added")
        elif p_utc:
            final_date = p_utc

    # ---- DESCRIPTION (so it is not lost when the .json is deleted) ----
    keep_json = False
    jd = js["description"] if js else ""
    if jd:
        if video:
            keep_json = True
            notes.append("the .json has a description that videos do not receive: .json preserved")
        else:
            pd = str(info.get("IFD0:ImageDescription") or info.get("XMP-dc:Description") or "").strip()
            if not pd:
                changes["ImageDescription"] = jd
                changes["XMP-dc:Description"] = jd
                notes.append("description added from the metadata")
                counters.append("description_added")
            elif pd != jd:
                keep_json = True
                notes.append("description different from the photo's one: .json preserved")

    return changes, final_date, notes, counters, keep_json


def phase_metadata(dest, command, geo_ok, report, pairing, copied):
    title("PHASE 2 of 3 - METADATA")

    media, jsons_per_folder = [], {}
    for entry in sorted(os.listdir(dest)):
        if not os.path.isdir(os.path.join(dest, entry)) or entry == DUPLICATES_FOLDER:
            continue
        for folder, subfolders, files in os.walk(os.path.join(dest, entry)):
            subfolders.sort()
            jsons_per_folder[folder] = {f for f in files if f.lower().endswith(".json")}
            for f in sorted(files):
                if os.path.splitext(f)[1].lower() in PHOTO_EXTENSIONS + VIDEO_EXTENSIONS:
                    media.append(os.path.join(folder, f))
    report.section("PHASE 2 - METADATA")
    if not media:
        print("No photos or videos found.")
        report.add("No photos or videos found.")
        return "no photos or videos found"

    et = ExifTool(command)
    try:
        # --- Reading the photos' data ---
        data = {}
        for i in range(0, len(media), 200):
            block = media[i:i + 200]
            out, _ = et.run(["-j", "-n", "-G1", "-a", "-m"] + READ_TAGS + block)
            try:
                for entry in json.loads(out or "[]"):
                    data[entry.get("SourceFile")] = entry
            except json.JSONDecodeError:
                pass
            print(f"\rReading the photos' data: {min(i + 200, len(media))}/{len(media)}", end="", flush=True)
        print()

        # --- Time zone from coordinates (cached, so each place is looked up once) ---
        tz_cache = {}

        def geo(pos):
            if not geo_ok:
                return None
            key = (round(pos[0], 2), round(pos[1], 2))
            if key not in tz_cache:
                out, _ = et.run(["-api", f"geolocation={pos[0]:.6f},{pos[1]:.6f}",
                                 "-j", "-GeolocationTimeZone"])
                try:
                    tz = json.loads(out)[0].get("GeolocationTimeZone")
                    ZoneInfo(tz)
                except Exception:
                    tz = None
                tz_cache[key] = tz
            return tz_cache[key]

        # --- Analysis and conflicts ---
        print("\nAnalysing photos and metadata. If the data differ, you will be asked.")
        print("Nothing is changed until you confirm (Ctrl+C to cancel).")
        plan, without_json, counts = [], [], {}
        for i, path in enumerate(media, 1):
            if i % 25 == 0 or i == len(media):
                print(f"\rAnalysing {i}/{len(media)}", end="", flush=True)
            folder, name = os.path.split(path)
            rel = os.path.relpath(path, dest)
            video = os.path.splitext(name)[1].lower() in VIDEO_EXTENSIONS
            # The .json is the one paired during the copy (same name, .json extension)
            json_path = pairing.get(path)
            if json_path is None and path not in copied:
                # file not coming from the copy (it was already in the destination): look by name
                jsons = jsons_per_folder.get(folder, set())
                same_name = os.path.splitext(name)[0] + ".json"
                found = same_name if same_name in jsons else find_json(name, jsons)
                json_path = os.path.join(folder, found) if found else None
            if json_path and not os.path.isfile(json_path):
                json_path = None
            json_name = os.path.basename(json_path) if json_path else None
            js = read_json(json_path) if json_path else None
            if js is None:
                without_json.append(rel)
                json_path = None
            changes, final_date, notes, counters, keep_json = evaluate(
                path, rel, data.get(path, {}), js, video, geo)
            if json_name:
                notes.insert(0, f"metadata: {json_name}")
            for c in counters:
                counts[c] = counts.get(c, 0) + 1
            plan.append({"path": path, "rel": rel, "changes": changes, "date": final_date,
                         "notes": notes, "json": json_path, "keep_json": keep_json, "ok": True})
        print()

        to_change = [p for p in plan if p["changes"]]
        c = lambda k: counts.get(k, 0)
        summary = [
            f"Files analysed:                     {len(plan)}",
            f"Without a .json file:               {len(without_json)}",
            f"Date added (.json or file name):    {c('date_added')}",
            f"Location added from the metadata:   {c('location_added')}",
            f"Description added:                  {c('description_added')}",
            f"Time zone added:                    {c('timezone_added')}",
            f"File name = photo, .json different: {c('name_confirms_photo')}  (photo kept)",
            f"File name = .json, photo different: {c('name_confirms_meta')}  (date from the name used)",
            f"Date conflicts:                     {c('date_conflict_p') + c('date_conflict_m')}"
            f"  (photo kept: {c('date_conflict_p')}, metadata used: {c('date_conflict_m')})",
            f"Location conflicts:                 {c('location_conflict_p') + c('location_conflict_m')}"
            f"  (photo kept: {c('location_conflict_p')}, metadata used: {c('location_conflict_m')})",
            f"Files to change:                    {len(to_change)}",
        ]
        title("METADATA SUMMARY")
        for r in summary:
            print(" " + r)
        write = yes_no("\nWrite the changes into the copied photos? (the originals stay untouched)")

        errors, deleted, preserved = [], 0, []
        if write:
            state["writing"] = True
            for i, p in enumerate(to_change, 1):
                print(f"\rWriting {i}/{len(to_change)}", end="", flush=True)
                arguments = ["-m", "-overwrite_original", "-E"]
                for t, v in p["changes"].items():
                    v = html.escape(str(v), quote=False).replace("\r", "").replace("\n", "&#xa;")
                    arguments.append(f"-{t}={v}")
                out, err = et.run(arguments + [p["path"]])
                if "1 image files updated" not in out and "1 image files unchanged" not in out:
                    p["ok"] = False
                    errors.append((p["rel"], (err or out).strip().replace("\n", " | ")))
            print()
            # File date (the one shown by file managers) = date taken
            for p in plan:
                if p["date"] and p["ok"]:
                    try:
                        ts = p["date"].timestamp()
                        os.utime(p["path"], (ts, ts))
                    except OSError:
                        pass
            # Deleting the .json files merged successfully
            per_json = {}
            for p in plan:
                if p["json"]:
                    per_json.setdefault(p["json"], []).append(p)
            for pj, entries in sorted(per_json.items()):
                if all(e["ok"] and not e["keep_json"] for e in entries):
                    try:
                        os.remove(pj)
                        deleted += 1
                    except OSError:
                        preserved.append(os.path.relpath(pj, dest))
                else:
                    preserved.append(os.path.relpath(pj, dest))
            state["writing"] = False
            print(f"Done: {plural(len(to_change) - len(errors), 'file')} changed, {plural(len(errors), 'error')}.")
            print(f".json files deleted because merged successfully: {deleted}"
                  f"{f' (preserved: {len(preserved)})' if preserved else ''}.")
        else:
            print("No changes written: all the .json files stay.")

        # --- Report ---
        report.add(f"Default time zone: {DEFAULT_TZ}"
                   f"{'' if geo_ok else ' (used for everything: time zone from coordinates not available)'}",
                   f"Tolerances: date {DATE_TOLERANCE_SECONDS} s, location {POSITION_TOLERANCE_METERS} m",
                   "", *summary, "")
        if write:
            report.add("Changes WRITTEN.", f".json deleted because merged successfully: {deleted}")
        else:
            report.add("NO changes written: all the .json files stayed.")
        if errors:
            report.add("", f"--- Write errors ({len(errors)}): their .json files stayed ---")
            for rel, e in errors:
                report.add(rel, f"    {e}")
        if preserved:
            report.add("", f"--- Preserved .json files ({len(preserved)}) ---", *preserved)
        report.add("", f"--- Files without a .json ({len(without_json)}) ---", *without_json)
        report.add("", "--- Details of the changed files and of the conflicts ---")
        for p in plan:
            if p["changes"] or any("CONFLICT" in n or "preserved" in n or "file name" in n for n in p["notes"]):
                report.add("", p["rel"], *[f"    {n}" for n in p["notes"]])
                if write:
                    for t, v in p["changes"].items():
                        v = str(v).replace("\n", " / ")
                        report.add(f"    written {t} = {v if v != '' else '(deleted)'}")
        report.save()
        if write:
            return (f"metadata written into {plural(len(to_change) - len(errors), 'file')}; {deleted} .json "
                    f"merged and deleted, {len(preserved)} left next to their photo")
        return "no metadata written: all the .json files are still next to their photo"
    finally:
        et.close()


# ===================== PHASE 3: MERGE =====================

def phase_merge(dest, report, pairing):
    title("PHASE 3 of 3 - MERGE INTO A SINGLE FOLDER")
    dup_folder = os.path.join(dest, DUPLICATES_FOLDER)
    identical_folder = os.path.join(dup_folder, "1 - Identical")
    different_folder = os.path.join(dup_folder, "2 - Same name, different content")
    meta_folder = os.path.join(dup_folder, "3 - Older metadata")

    # The files to move: everything in the subfolders
    sources, subfolders = [], []
    for entry in sorted(os.listdir(dest)):
        p = os.path.join(dest, entry)
        if os.path.isdir(p) and entry != DUPLICATES_FOLDER:
            subfolders.append(p)
            for folder, sub, files in os.walk(p):
                sources.extend(os.path.join(folder, f) for f in files)

    # The remaining .json files (not merged in phase 2) travel together with their photo,
    # always with the same name: IMG_1.jpg + IMG_1.json
    pair = {m: j for m, j in pairing.items() if os.path.isfile(m) and os.path.isfile(j)}
    paired_jsons = set(pair.values())
    sources = sorted(f for f in sources if f not in paired_jsons)

    seen, origin, original_name = {}, {}, {}
    pair_dest = {}          # placed photo -> its .json
    following_jsons = set() # .json files following their photo
    for entry in os.listdir(dest):                 # files already in the main folder
        p = os.path.join(dest, entry)
        if os.path.isfile(p) and entry not in (REPORT_NAME, SESSION_NAME):
            seen[entry] = [p]
            origin[p] = "was already in the destination"

    details = []
    unique = identical = different = older_meta = 0

    def move(src_path, dst_path):
        os.makedirs(os.path.dirname(dst_path), exist_ok=True)
        shutil.move(src_path, dst_path)

    def free_spot(folder, name, with_json):
        """A free name in the folder; if the file has a .json, "name.json" must be free too."""
        base, ext = os.path.splitext(name)
        if not base:
            base, ext = name, ""
        candidate, n = name, 1
        while os.path.lexists(os.path.join(folder, candidate)) or (
                with_json and os.path.lexists(os.path.join(folder, os.path.splitext(candidate)[0] + ".json"))):
            candidate = f"{base}_{n}{ext}"
            n += 1
        return os.path.join(folder, candidate)

    def move_with_json(f, target, rel):
        """Moves the file and, if it has one, its .json with the same name."""
        move(f, target)
        j = pair.get(f)
        if not j or not os.path.isfile(j):
            return ""
        jt = os.path.splitext(target)[0] + ".json"
        move(j, jt)
        pair_dest[target] = jt
        following_jsons.add(jt)
        seen.setdefault(os.path.basename(jt), []).append(jt)
        origin[jt] = os.path.splitext(rel)[0] + ".json"
        return "  (with its .json)"

    for i, f in enumerate(sources, 1):
        name = os.path.basename(f)
        rel = os.path.relpath(f, dest)
        with_json = f in pair

        if name not in seen:
            # New name: it goes into the main folder
            target = free_spot(dest, name, with_json)
            move_with_json(f, target, rel)
            seen[name] = [target]
            origin[target] = rel
            unique += 1
        else:
            candidates = seen[name]
            # Check 1: identical to one of the files with the same name?
            same = next((g for g in candidates if os.path.isfile(g)
                         and filecmp.cmp(f, g, shallow=False)), None)
            # Check 2: for a .json without a photo, same date and place taken?
            equiv, fm, gm = None, None, None
            if not same and name.lower().endswith(".json"):
                fm = json_comparison(f)
                if fm:
                    for g in candidates:
                        if g in following_jsons or not os.path.isfile(g):
                            continue
                        gm = json_comparison(g)
                        if gm and gm["key"] == fm["key"]:
                            equiv = g
                            break

            if same:
                target = free_spot(identical_folder, name, with_json)
                extra = move_with_json(f, target, rel)
                original_name[target] = name
                identical += 1
                details.append(f"IDENTICAL  {rel}{extra}\n           moved to:  {os.path.relpath(target, dest)}"
                               f"\n           same as:   {os.path.relpath(same, dest)}  ({origin[same]})\n")
            elif equiv:
                if fm["recent"] > gm["recent"]:
                    # The new one is more recent: it takes the place of the old one
                    old = free_name(meta_folder, name)
                    move(equiv, old)
                    move(f, equiv)
                    original_name[old] = name
                    details.append(
                        f"METADATA   {rel}\n           same date ({fm['taken']}) and place ({fm['place']})"
                        f" as: {os.path.relpath(equiv, dest)}\n           this one is more recent "
                        f"({fm['recent_text']} vs {gm['recent_text']}): kept in its place\n"
                        f"           the older version ({origin[equiv]}) was moved to: "
                        f"{os.path.relpath(old, dest)}\n")
                    origin[old], origin[equiv] = origin[equiv], rel
                else:
                    target = free_name(meta_folder, name)
                    move(f, target)
                    original_name[target] = name
                    details.append(
                        f"METADATA   {rel}\n           same date ({fm['taken']}) and place ({fm['place']})"
                        f" as: {os.path.relpath(equiv, dest)}  ({origin[equiv]})\n           this one is "
                        f"older ({fm['recent_text']} vs {gm['recent_text']}): moved to: "
                        f"{os.path.relpath(target, dest)}\n")
                older_meta += 1
            else:
                target = free_spot(different_folder, name, with_json)
                extra = move_with_json(f, target, rel)
                first = candidates[0]
                candidates.append(target)
                origin[target] = rel
                original_name[target] = name
                different += 1
                details.append(f"DIFFERENT  {rel}{extra}\n           moved to:  {os.path.relpath(target, dest)}"
                               f"\n           same name as: {os.path.relpath(first, dest)}  ({origin[first]})\n")

        if i % 200 == 0 or i == len(sources):
            print(f"\r  {i}/{len(sources)} files moved", end="", flush=True)
    print()

    # The copied subfolders are now empty: delete them
    for p in subfolders:
        for folder, sub, files in os.walk(p, topdown=False):
            try:
                os.rmdir(folder)
            except OSError:
                pass

    duplicates = identical + different + older_meta
    summary = [
        f"Files with a unique name:              {unique}",
        f"Identical duplicates (same content):   {identical}",
        f"Same name, different content:          {different}",
        f"Equivalent .json without a photo:      {older_meta}  (same date and place as an existing one)",
        f".json left next to their photo:        {len(pair_dest)}  (same name, .json extension)",
    ]
    if duplicates:
        outcome = (f"DUPLICATES FOUND: {duplicates} ({identical} identical, {different} with the same name "
                   f"but different content, {older_meta} equivalent .json)")
    else:
        outcome = "NO DUPLICATES FOUND: all the files had different names."
    print()
    for r in summary:
        print("  " + r)
    print("\n  " + outcome)

    report.section("PHASE 3 - MERGE")
    report.add(outcome, "", *summary, "",
               'For .json files without a photo, "more recent" is based on the modification date written',
               "in the file or, if missing, on the date it was uploaded to Google Photos.", "",
               *details)
    report.save()

    if not duplicates:
        return outcome

    # ---- Pause to check ----
    title("PAUSE - You can now check the duplicates")
    print(f" Folder:  {dup_folder}")
    print(f" Details: {report.path}")
    print()
    print(" You can also delete the photos you do not need:")
    print(" when you continue, only the remaining ones will be used.")
    open_in_viewer(dup_folder)
    input("\nWhen you are done, press Enter to continue...")

    # ---- Restore ----
    def count(folder):
        if not os.path.isdir(folder):
            return 0
        return sum(1 for e in os.listdir(folder)
                   if os.path.isfile(os.path.join(folder, e)) and os.path.join(folder, e) not in following_jsons)

    restore_lines = []

    def restore(folder):
        if not os.path.isdir(folder):
            return
        n = 0
        for e in sorted(os.listdir(folder)):
            f = os.path.join(folder, e)
            if not os.path.isfile(f) or f in following_jsons:
                continue                      # .json files move together with their photo
            j = pair_dest.get(f)
            j = j if j and os.path.isfile(j) else None
            target = free_spot(dest, original_name.get(f, e), j is not None)
            shutil.move(f, target)
            if j:
                shutil.move(j, os.path.splitext(target)[0] + ".json")
            n += 1
            restore_lines.append(f"RESTORED   {os.path.relpath(f, dest)}{'  (with its .json)' if j else ''}\n"
                                 f"           now named: {os.path.basename(target)}\n")
        try:
            os.rmdir(folder)
        except OSError:
            pass
        print(f"  {plural(n, 'file')} moved back from \"{os.path.basename(folder)}\"")

    while True:
        print("\nWhat do you want to do with the duplicates?")
        print("  1) Move back to the main folder only the ones with the same name but different")
        print(f"     content ({plural(count(different_folder), 'file')})")
        print("  2) Move back all of them: different, identical and equivalent .json")
        print(f"     ({count(different_folder)} + {count(identical_folder)} + {count(meta_folder)} files,"
              f" this creates duplicates)")
        print("  3) Leave them where they are")
        choice = input("Choice [1/2/3]: ").strip()
        if choice == "1":
            restore(different_folder)
            break
        if choice == "2":
            restore(different_folder)
            restore(identical_folder)
            restore(meta_folder)
            break
        if choice == "3":
            print("  Nothing was moved back.")
            break
        print("  Type 1, 2 or 3.")

    try:
        os.rmdir(dup_folder)       # only if it is now empty
    except OSError:
        pass
    report.section(f"RESTORE - {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    report.add(*(restore_lines or ["No files moved back."]))
    report.save()
    return outcome


# ========================= Main program =========================

def keep_going(number, done, next_step, if_you_stop, dest, report):
    """Pause at the end of a phase. Returns False if you want to stop."""
    if not PAUSE_BETWEEN_PHASES:
        return True
    title(f"PAUSE - Phase {number} of 3 completed")
    print(f" {done}")
    print(f" Folder: {dest}  (opened in the file manager)")
    print(" You can check it and delete the files you do not need, but do not rename them:")
    print(" photos and .json files must keep the same name to stay paired.")
    open_in_viewer(dest)
    try:
        if yes_no(f"\nContinue with {next_step}?"):
            return True
    except (KeyboardInterrupt, EOFError):
        print()
    print(f"\nStopping here. {if_you_stop}")
    print("\n" + how_to_continue(number))
    report.add("", f"*** STOPPED AFTER PHASE {number}, on request ***")
    report.save()
    print(f"\nReport: {report.path}")
    return False


# ---------- Session: what has already been done in a working folder ----------

def save_session(dest, session, pairing, copied):
    """Writes the session file (safely: first a temporary file, then it replaces the old one)."""
    data = {
        "version": 1,
        "source": session.get("source", ""),
        "completed_phases": sorted(session.get("completed_phases", [])),
        "pairing": {os.path.relpath(m, dest): os.path.relpath(j, dest) for m, j in pairing.items()},
        "copied": sorted(os.path.relpath(c, dest) for c in copied),
    }
    path = os.path.join(dest, SESSION_NAME)
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(path + ".tmp", path)
    except OSError as e:
        print(f"Warning: cannot save the session file ({e}).")


def load_session(dest):
    """Returns (session, pairing, copied) or None if there is none."""
    d = load_json(os.path.join(dest, SESSION_NAME))
    if not d:
        return None
    pairing = {os.path.join(dest, m): os.path.join(dest, j)
               for m, j in (d.get("pairing") or {}).items()}
    copied = {os.path.join(dest, c) for c in (d.get("copied") or [])}
    session = {"source": d.get("source", ""), "completed_phases": d.get("completed_phases") or []}
    return session, pairing, copied


def rebuild_pairing(dest):
    """Without a session file: pairs photos and .json files by name (IMG_1.jpg + IMG_1.json)."""
    pairing, copied = {}, set()
    for entry in sorted(os.listdir(dest)):
        p = os.path.join(dest, entry)
        if not os.path.isdir(p) or entry == DUPLICATES_FOLDER:
            continue
        for folder, sub, files in os.walk(p):
            for f in files:
                path = os.path.join(folder, f)
                copied.add(path)
                if not f.lower().endswith(".json"):
                    j = os.path.join(folder, os.path.splitext(f)[0] + ".json")
                    if os.path.isfile(j):
                        pairing[path] = j
    return pairing, copied


def has_subfolders(dest):
    return any(os.path.isdir(os.path.join(dest, e)) and e != DUPLICATES_FOLDER
               for e in os.listdir(dest))


# ---------- Initial questions ----------

def desktop_folder():
    try:
        r = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except Exception:
        pass
    return os.path.expanduser("~/Desktop")


def ask_source():
    while True:
        src = clean_path(input("Folder of the export to merge (you can also drag it here): "))
        if src and os.path.isdir(src):
            return os.path.realpath(src)
        print("Folder not found, try again.")


def ask_destination(src):
    default = os.path.join(desktop_folder(), DESTINATION_NAME)
    dest = default if yes_no(f'Create the folder "{default}"?') else None
    while True:
        if dest is None:
            dest = clean_path(input("Destination path: "))
            if not dest:
                dest = None
                continue
        dest = os.path.realpath(dest)
        if dest == src or dest.startswith(src + os.sep) or src.startswith(dest + os.sep):
            print("The destination cannot be inside the source, nor contain it. Try again.")
            dest = None
            continue
        if os.path.exists(dest) and not os.path.isdir(dest):
            print("A file with that name already exists. Try again.")
            dest = None
            continue
        if os.path.isdir(dest) and os.listdir(dest):
            print(f'The folder "{dest}" already exists and is not empty.')
            if os.path.isfile(os.path.join(dest, SESSION_NAME)):
                print("It contains work already started: to continue it, run the script again and")
                print("type 2, 2_ or 3 instead of starting over.")
            if not yes_no("Use it anyway? The files in it will be included in the merge.", False):
                dest = None
                continue
        return dest


def ask_working_folder():
    default = os.path.join(desktop_folder(), DESTINATION_NAME)
    if os.path.isdir(default) and yes_no(f'Is the working folder "{default}"?'):
        return os.path.realpath(default)
    while True:
        dest = clean_path(input("Working folder of the previous session (you can drag it here): "))
        if dest and os.path.isdir(dest):
            return os.path.realpath(dest)
        print("Folder not found, try again.")


def free_space(path):
    while not os.path.exists(path):
        path = os.path.dirname(path)
    return shutil.disk_usage(path).free


PHASE_NAMES = {1: "copy and names", 2: "metadata", 3: "merge into a single folder"}
RE_CHOICE = re.compile(r"^([123])(_?)$")


def ask_what_to_do():
    """Returns (first phase, last phase), or None for "?" (check a folder).
    "2" = phase 2 only, "2_" = from phase 2 onwards."""
    title("MERGE PHOTOS - What do you want to do?")
    print("   Enter or 1_  all phases, in order")
    print("   2_           start from phase 2 (metadata, then merge)")
    print("   3_           start from phase 3 (merge)")
    print("   1            phase 1 only (copy and names)")
    print("   2            phase 2 only (metadata)")
    print("   3            phase 3 only (merge)")
    print("   ?            check a folder: tells what has already been done")
    print("                and which phases you can run next")
    print()
    print("   The number is the phase; with _ the following phases run too.")
    print("   Phases: 1 = copy and names, 2 = metadata, 3 = merge into a single folder")
    while True:
        r = input("\nChoice: ").strip().replace(" ", "")
        if r == "":
            r = "1_"
        if r == "?":
            return None
        m = RE_CHOICE.match(r)
        if m:
            first = int(m.group(1))
            last = 3 if m.group(2) else first
            if m.group(2) and first == 3:
                print(f"  -> phase 3 ({PHASE_NAMES[3]}), which is the last one")
            elif first == last:
                print(f"  -> phase {first} only ({PHASE_NAMES[first]})")
            else:
                print(f"  -> from phase {first} to 3: " + "  ->  ".join(PHASE_NAMES[f] for f in range(first, 4)))
            return first, last
        print("  Not understood: type 1, 2 or 3 for a single phase, or 1_, 2_, 3_ to also run")
        print("  the following phases (Enter = all phases, ? = check a folder).")


def how_to_continue(phase):
    """Hint for the next session, after finishing the given phase."""
    return (f"To continue in another session: run the script again, type {phase + 1} "
            f"(phase {phase + 1} only)\nor {phase + 1}_ (from phase {phase + 1} onwards) and give this folder.")


# ---------- Checking a folder ----------

RE_GOOGLE_JSON = re.compile(r"\.supplemental-|\.(jpe?g|png|heic|heif|webp|gif|mp4|mov|m4v|3gp)(\(\d+\))?\.json$",
                            re.IGNORECASE)
RE_MARKER = re.compile(r"\*\*\* (STOPPED AFTER PHASE (\d)|INTERRUPTED BY THE USER \(phase ([\d.]+)\)"
                       r"|Session ended after phase (\d))")


def number_text(n):
    return f"{n:,}"


def last_event(dest):
    """The last interruption or stop recorded in the report: ("stopped"|"interrupted", phase) or None."""
    try:
        with open(os.path.join(dest, REPORT_NAME), encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        if line.startswith("NEW SESSION"):
            return None                      # another session started after the last stop
        m = RE_MARKER.search(line)
        if m:
            if m.group(3):
                return ("interrupted", float(m.group(3)))
            return ("stopped", int(m.group(2) or m.group(4)))
    return None


def folder_statistics(dest):
    subfolders = sorted(e for e in os.listdir(dest)
                        if os.path.isdir(os.path.join(dest, e)) and e != DUPLICATES_FOLDER)
    media = google_json = same_name_json = other_json = 0
    for e in subfolders:
        for folder, sub, files in os.walk(os.path.join(dest, e)):
            stems = {os.path.splitext(f)[0] for f in files if not f.lower().endswith(".json")}
            for f in files:
                if f.lower().endswith(".json"):
                    if RE_GOOGLE_JSON.search(f):
                        google_json += 1
                    elif f[:-5] in stems:
                        same_name_json += 1
                    else:
                        other_json += 1
                elif os.path.splitext(f)[1].lower() in PHOTO_EXTENSIONS + VIDEO_EXTENSIONS:
                    media += 1
    root_media = sum(1 for e in os.listdir(dest) if os.path.isfile(os.path.join(dest, e))
                     and os.path.splitext(e)[1].lower() in PHOTO_EXTENSIONS + VIDEO_EXTENSIONS)
    dup_folder = os.path.join(dest, DUPLICATES_FOLDER)
    duplicates = sum(len(fs) for _, _, fs in os.walk(dup_folder)) if os.path.isdir(dup_folder) else 0
    return {"subfolders": subfolders, "media": media, "google_json": google_json,
            "same_name_json": same_name_json, "other_json": other_json,
            "root_media": root_media, "duplicates": duplicates}


def check_folder():
    """Analyses a folder and suggests the possible phases.
    Returns (first phase, last phase, path) or None."""
    while True:
        path = clean_path(input("\nFolder to check (you can also drag it here): "))
        if path and os.path.isdir(path):
            path = os.path.realpath(path)
            break
        print("Folder not found, try again.")

    st = folder_statistics(path)
    loaded = load_session(path)
    event = last_event(path)
    notes, options = [], []      # options: (choice, description); the first one is recommended

    title("FOLDER CHECK")
    print(f" {path}")
    if st["subfolders"]:
        listing = ", ".join(st["subfolders"][:4]) + (" ..." if len(st["subfolders"]) > 4 else "")
        print(f" Subfolders: {len(st['subfolders'])} ({listing})")
    print(f" Photos and videos in the subfolders: {number_text(st['media'])}"
          f"   in the main folder: {number_text(st['root_media'])}")
    print(f" .json: {number_text(st['google_json'])} with Google's name, "
          f"{number_text(st['same_name_json'])} with the same name as the photo, "
          f"{number_text(st['other_json'])} others")
    if st["duplicates"]:
        print(f" In \"{DUPLICATES_FOLDER}\": {plural(st['duplicates'], 'file')}")
    print()

    if loaded:
        done = loaded[0]["completed_phases"]
        next_phase = max(done) + 1 if done else 1
        notes.append(f"This is a working folder of this script. Completed phases: "
                     f"{', '.join(f'{f} ({PHASE_NAMES[f]})' for f in done) or 'none'}.")
        if event and event[0] == "interrupted":
            notes.append(f"The last session was interrupted during phase {int(event[1])}.")
        elif event:
            notes.append(f"The last session stopped after phase {event[1]}.")
        if not st["subfolders"]:
            notes.append("There are no more folders to merge: the work seems finished.")
        elif next_phase == 1:
            notes.append("The copy was not completed: delete this folder and start over")
            notes.append("with 1_, giving the Google export as the source.")
        elif next_phase == 2:
            if event and event[0] == "interrupted" and int(event[1]) == 2:
                notes.append("Running phase 2 again is safe: the photos already fixed will be found in order.")
            options = [("2_", "metadata and then merge (recommended)"),
                       ("2", "metadata only, to check it before merging"),
                       ("3", "merge only, skipping the metadata (the photos would not get\n"
                             "        dates and locations from the .json files)")]
        else:
            if event and event[0] == "interrupted" and int(event[1]) == 3:
                notes.append("Phase 3 will continue by moving the remaining files.")
            options = [("3", "merge into a single folder (recommended)")]
            if st["same_name_json"]:
                options.append(("2_", f"run the metadata again and then merge (.json still to merge: "
                                      f"{number_text(st['same_name_json'])})"))
    elif st["subfolders"] and st["google_json"] and st["google_json"] >= st["same_name_json"]:
        notes.append("It looks like a Google Photos export not processed yet: the .json files still")
        notes.append("have their original names. You can use it as the SOURCE (it is copied, not changed).")
        options = [("1_", "all phases, using this folder as the source (recommended)"),
                   ("1", "copy and names only, using this folder as the source")]
    elif st["subfolders"] and (st["media"] or st["same_name_json"]):
        if event and event[0] == "interrupted" and int(event[1]) == 1:
            notes.append("The copy was interrupted halfway: delete this folder and start over")
            notes.append("with 1_, giving the Google export as the source.")
        else:
            notes.append("It looks like a working folder, but without a session file: the script")
            notes.append("will pair photos and .json files by name (IMG_1.jpg + IMG_1.json).")
            if event and event[0] == "interrupted":
                notes.append(f"The last session was interrupted during phase {int(event[1])}.")
            elif event:
                notes.append(f"The last session stopped after phase {event[1]}.")
            if st["same_name_json"]:
                notes.append(f"There are {number_text(st['same_name_json'])} .json files next to the photos: "
                             f"phase 2 has probably not been done yet.")
                options = [("2_", "metadata and then merge (recommended)"),
                           ("2", "metadata only"),
                           ("3", "merge only, skipping the metadata")]
            else:
                notes.append("There are no .json files next to the photos: phase 2 has probably been done.")
                options = [("3", "merge into a single folder (recommended)"),
                           ("2_", "run the metadata again anyway and then merge")]
    elif st["root_media"]:
        notes.append("All the photos are already in the main folder: the work seems finished.")
        if st["duplicates"]:
            notes.append(f"\"{DUPLICATES_FOLDER}\" still contains {plural(st['duplicates'], 'file')}:"
                         f" the duplicates you chose not to move back.")
    else:
        notes.append("No photos or videos to process were found in this folder.")

    for n in notes:
        print(" " + n)
    if not options:
        print("\n There is no phase to suggest for this folder.")
        return None

    print("\n What you can do:")
    for choice, description in options:
        print(f"   {choice:<4} {description}")
    valid = {c for c, _ in options}
    while True:
        r = input(f"\nChoice (Enter = {options[0][0]}, q = quit): ").strip().replace(" ", "")
        if r.lower() == "q":
            return None
        r = r or options[0][0]
        if r in valid:
            m = RE_CHOICE.match(r)
            first = int(m.group(1))
            return first, (3 if m.group(2) else first), path
        print(f"  Type one of these: {', '.join(sorted(valid))}")


# ---------- Running the phases ----------

def partial_end(phase, dest, report):
    """Stops because only up to this phase was requested."""
    title(f"PHASE {phase} COMPLETED")
    print(f" Folder: {dest}")
    print(" " + how_to_continue(phase).replace("\n", "\n "))
    print(f" Report: {report.path}")
    report.add("", f"*** Session ended after phase {phase}, as requested ***")
    report.save()


def run_phases(first_phase, last_phase, dest, report, session, pairing, copied,
               command=None, geo_ok=False, copy_data=None):
    try:
        if first_phase <= 1:
            state["phase"] = 1
            phase_copy(*copy_data, report)
            session["completed_phases"] = [1]
            save_session(dest, session, pairing, copied)
            state["phase"] = 1.5
            if last_phase == 1:
                partial_end(1, dest, report)
                return
            if not keep_going(
                    1, "Copy and names completed: the folders are still separate and the metadata is not merged yet.",
                    "the metadata (phase 2)",
                    "The destination contains the copied folders, with shortened names\n"
                    "and every .json with the same name as its photo.", dest, report):
                return

        if first_phase <= 2:
            state["phase"] = 2
            metadata_outcome = phase_metadata(dest, command, geo_ok, report, pairing, copied)
            session["completed_phases"] = sorted(set(session["completed_phases"]) | {1, 2})
            save_session(dest, session, pairing, copied)
            state["phase"] = 2.5
            if last_phase == 2:
                partial_end(2, dest, report)
                return
            if not keep_going(
                    2, f"Metadata completed: {metadata_outcome}.",
                    "the merge into a single folder (phase 3)",
                    "The destination contains the copied folders, still separate,\n"
                    f"with this result: {metadata_outcome}.", dest, report):
                return

        state["phase"] = 3
        outcome = phase_merge(dest, report, pairing)
        state["phase"] = 4
        try:
            os.remove(os.path.join(dest, SESSION_NAME))   # work finished
        except OSError:
            pass
        title("FINISHED")
        print(f" {outcome}")
        print(f" The photos are in:  {dest}")
        print(f" Full report:        {report.path}")
    except KeyboardInterrupt:
        messages = {
            1: "Copy interrupted: the destination contains a partial copy.\n"
               "To start over, delete the destination and type 1_ (or 1).",
            2: ("Interrupted while writing the metadata: some photos have already been changed.\n"
                "You can continue by typing 2_ (or 2): the photos already fixed will be found in order."
                if state["writing"] else
                "Interrupted: no metadata was written. You can continue by typing 2_ (or 2)."),
            3: "Merge interrupted: some files have already been moved.\n"
               "You can continue by typing 3: it will move the remaining ones.",
        }
        print("\n\n" + messages.get(state["phase"], "Interrupted."))
        print("The original files were not touched.")
        report.add("", f"*** INTERRUPTED BY THE USER (phase {state['phase']}) ***")
        report.save()


def main():
    enable_completion()
    path = None
    choice = ask_what_to_do()
    if choice is None:                       # "?": check a folder
        result = check_folder()
        if result is None:
            return
        first_phase, last_phase, path = result
    else:
        first_phase, last_phase = choice

    # ---- From phase 1 ----
    if first_phase == 1:
        src = path or ask_source()
        if path:
            print(f"\nSource: {src}")
        dest = ask_destination(src)
        command, geo_ok = prepare_exiftool() if last_phase >= 2 else (None, False)
        copies, total, pairing, shortened, made_unique = prepare_copy(src, dest)
        copied = {t for _, t in copies}
        if not copies:
            print("The source folder has no subfolders containing files.")
            return
        available = free_space(dest)
        title("READY TO START")
        print(f" Source:       {src}")
        print(f" Destination:  {dest}")
        print(f" To copy:      {plural(len(copies), 'file')}, {size_text(total)}")
        print(f" Shortened names (text between the first and last dot removed): {len(shortened)}")
        print(f" Free space:   {size_text(available)}")
        if total > available * 0.98:
            print("\nNot enough free space for the copy.")
            return
        if not yes_no("\nStart?"):
            return
        os.makedirs(dest, exist_ok=True)
        report = Report(os.path.join(dest, REPORT_NAME))
        report.add(f"REPORT - {datetime.now().strftime('%Y-%m-%d %H:%M')}",
                   f"Source:      {src}", f"Destination: {dest}")
        session = {"source": src, "completed_phases": []}
        run_phases(1, last_phase, dest, report, session, pairing, copied, command, geo_ok,
                   (copies, total, pairing, shortened, made_unique))
        return

    # ---- From an intermediate phase ----
    dest = path or ask_working_folder()
    if not has_subfolders(dest):
        print("\nThis folder has no more folders to process:")
        print("the merge has probably been completed already.")
        return
    loaded = load_session(dest)
    if loaded:
        session, pairing, copied = loaded
        done = session["completed_phases"]
        next_phase = max(done) + 1 if done else 1
        print(f"\nIn this folder: completed phases {', '.join(map(str, done)) or 'none'}.")
        if next_phase == 1:
            print("The copy was not completed: start over by typing 1_ (or 1).")
            return
        if next_phase > 3:
            print("All the phases have already been done.")
            return
        if first_phase > next_phase:
            print(f"Phase {next_phase} has not been done yet.")
            if not yes_no(f"Start from phase {first_phase} anyway?", False):
                print(f"Running phase {next_phase} first.")
                first_phase = next_phase
        elif first_phase < next_phase:
            print(f"Phase {first_phase} has already been done.")
            if not yes_no("Run it again?", False):
                if next_phase > last_phase:
                    print(f"Nothing else to do with this choice: the next phase to run is {next_phase}.")
                    return
                first_phase = next_phase
    else:
        print("\nNo session file in this folder: photos and .json files are paired by name")
        print("(IMG_1.jpg + IMG_1.json).")
        session = {"source": "", "completed_phases": [1]}
        pairing, copied = rebuild_pairing(dest)
        save_session(dest, session, pairing, copied)

    command, geo_ok = prepare_exiftool() if first_phase <= 2 else (None, False)
    report = Report(os.path.join(dest, REPORT_NAME))
    report.load()
    last_phase = max(last_phase, first_phase)
    phases = f"phase {first_phase}" if first_phase == last_phase else f"phases {first_phase} to {last_phase}"
    report.section(f"NEW SESSION - {datetime.now().strftime('%Y-%m-%d %H:%M')} - {phases}")
    report.save()
    print(f"\nRunning: {phases}.")
    run_phases(first_phase, last_phase, dest, report, session, pairing, copied, command, geo_ok)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\nInterrupted.")
    try:
        input("\nPress Enter to close...")
    except (EOFError, KeyboardInterrupt):
        pass
