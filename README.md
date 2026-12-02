# Google Photos Takeout Merger

Merge a Google Photos export from [Google Takeout](https://takeout.google.com) into a single folder, writing the dates, GPS locations and descriptions stored in the `.json` sidecar files back into your photos and videos.

The script detects the right time zone from the coordinates, asks you when the photo and its metadata disagree, and handles duplicate file names without overwriting anything. Your original export is never modified.

## Why

A Google Photos export is awkward to use outside Google Photos:

- Photos are split into many folders (one per year plus one per album), and the same photo often appears in several of them.
- The capture date and location of many files live only in a separate `.json` file, which other photo apps ignore. Photos received via messaging apps, screenshots and edited copies are typical examples.
- The modification date of every extracted file is the day you unzipped the archive, so file managers sort everything wrong.
- Google sometimes stores the capture time with the wrong time zone, or keeps a date you corrected in Google Photos only in the `.json`.

`merge_photos.py` puts everything into one folder, with the metadata inside the files where every app can read it.

## Features

- **Restores metadata into the files**: capture date and time, time-zone offset, GPS coordinates (with altitude) and descriptions, for both photos and videos.
- **Per-field comparison** between the photo and its `.json`:
  - equal values: the photo's data is kept;
  - values missing in the photo: they are filled in from the `.json`;
  - different values: the script shows both values (with map links for locations) and asks which one to keep.
- **Time-zone aware**: the local time is computed from the coordinates of the photo or of the `.json`, including daylight saving time on the day the photo was taken. Without coordinates it uses your computer's time zone.
- **Double check with the file name**: when a file name contains a date and time (for example `IMG_20230615_143000.jpg`) that matches either the photo or the `.json`, that date is used without asking. WhatsApp files are excluded, because the date in their name is when they were shared.
- **Finds the right `.json`** even when Google truncated its name, for numbered copies such as `IMG_1234(1).jpg`, and for edited copies such as `IMG_1234-edited.jpg` that have no `.json` of their own.
- **Fixes wrong extensions**: images whose content does not match their extension, such as JPEG files named `.png` (which Google Photos produces when it compresses pictures), are renamed with the right extension. Otherwise their metadata could not be written.
- **Cleaner file names**: it can remove everything between the first and the last dot (`Screenshot_..._com.example.app.jpg` becomes `Screenshot_..._com.jpg`), and it gives every `.json` the same name as its photo (`IMG_1.jpg` + `IMG_1.json`).
- **Duplicate handling**: files with the same name are compared byte by byte. Identical copies and different files sharing a name are set aside for you to review, then you can bring them back into the main folder under a new name.
- **Safe by design**: it works on a copy, writes nothing until you confirm, never overwrites a file, and logs every decision in a report.
- **Work in several sessions**: you can stop after any phase and continue later. A `?` option inspects a folder and tells you what has been done and what you can run next.

## Requirements

- **Python 3.9 or newer.** No extra Python packages are needed.
- **[ExifTool](https://exiftool.org) 12.78 or newer**, which is needed to find the time zone from coordinates. If it is missing or too old, the script offers to download it into `~/.local/share/` (no administrator rights needed). ExifTool requires Perl, which is preinstalled on most Linux distributions.
- **Disk space** for a full copy of the export.

The script is developed and tested on Ubuntu Linux. It should work on other Linux distributions; macOS and Windows are untested.

## Installation

Download `merge_photos.py` and `settings.py` into the same folder, or clone the repository:

```bash
git clone https://github.com/Andrea-Stasi/google-photos-takeout-merger.git
cd google-photos-takeout-merger
```

## Usage

1. Download your Google Photos export from [Google Takeout](https://takeout.google.com) and extract all the archives into a single folder. You should end up with one folder containing the year and album subfolders.
2. Run the script from a terminal:

   ```bash
   python3 merge_photos.py
   ```

3. Choose what to do:

   | Input        | Action                                                           |
   |--------------|------------------------------------------------------------------|
   | Enter or `1_` | All phases, in order                                            |
   | `2_`         | From phase 2 onwards (metadata, then merge)                      |
   | `3_` or `3`  | Phase 3 only (merge)                                             |
   | `1`          | Phase 1 only (copy and names)                                    |
   | `2`          | Phase 2 only (metadata)                                          |
   | `?`          | Check a folder: shows what has been done and suggests next steps |
   | `c`          | Combine two folders copied with phase 1 (see below)              |

   The number is the phase; adding `_` also runs the following phases.

4. Give the export folder and a destination (by default `All Photos` on your Desktop). You can type a path, drag the folder into the terminal, or use Tab to complete paths.

### The three phases

**1. Copy and names.** Copies every subfolder of the export into the destination. Files directly inside the export folder, outside any subfolder, are not copied. While copying, it shortens the file names, fixes extensions that do not match the content, renames each `.json` after its photo and makes names unique within each folder.

**2. Metadata.** Reads the data inside every photo and video, compares it with its `.json` and asks you about any conflicts. It then shows a summary and writes the changes only after you confirm. Each file's modification date is set to its capture date. The `.json` files that were merged successfully are deleted from the copy.

**3. Merge.** Moves every file into the main destination folder and reports whether duplicates were found. Files whose name is already taken go to `Duplicate names/`:

```
All Photos/
├── IMG_20230615_143000.jpg
├── ...
├── Duplicate names/
│   ├── 1 - Identical/                      same name and same content
│   ├── 2 - Same name, different content/
│   └── 3 - Older metadata/                 .json without a photo, same date and place as another one
└── _Merge info/
    ├── _report.txt                         every decision taken, phase by phase
    └── settings_used.py                    the settings of this run, ready to be copied into settings.py
```

While the work is in progress, `_report.txt` and `_session.json` stay in the main folder. When phase 3 is finished, the session file is deleted and the report is moved into `_Merge info/` together with a copy of the settings used, so that only photos and videos are left among your files.

After you review the duplicates, you can move back into the main folder either only the files with the same name but different content, or all of them. They get a new name such as `IMG_1234_1.jpg`. Any `.json` still present always travels with its photo and keeps the same name.

The script pauses at the end of phases 1 and 2, so you can check the result and decide whether to continue.

### Resolving conflicts

When the photo and its `.json` disagree, you will see something like this:

```
CONFLICT #3 (DATE): Photos from 2018/DSC_0042.jpg
  in the photo:     2018-11-04 09:30:15  (no time zone, read as Europe/London)
  in the metadata:  2018-11-04 08:30:15  (Europe/London, +00:00)
  difference:       1 hour (photo is later)
  note: a whole number of hours. Usually the photo's time is right: for photos
        without a time zone Google often used the one of the upload day
```

If the file name contains a date and time that matches neither value, it is shown as a third reference (`in the name:`).

| Key  | Meaning                                                       |
|------|---------------------------------------------------------------|
| `p`  | keep the photo's data                                         |
| `m`  | use the metadata from the `.json`                             |
| `pp` | keep the photo, now and for all the following conflicts of the same kind |
| `mm` | use the metadata, now and for all the following conflicts of the same kind |
| `v`  | open the photo to look at it                                  |

Two rules of thumb:

- **A difference of whole hours** is usually a time-zone problem. Google had to guess the time zone of photos that do not store one, and the photo's time is normally right.
- **A difference of days, months or years** usually means that the camera clock was wrong and the date was later corrected in Google Photos. That correction exists only in the `.json`, so the metadata is normally right.

### Combining two exports

If you have two exports, for example an old one and a newer one, or one export split into parts processed separately, you can combine them before phases 2 and 3:

1. Run phase 1 (`1`) on each export, with two different destinations.
2. Run the script, type `c`, and give the folder to empty (source) and the folder to keep (destination).

The folders that contain only files (for example `Photos from 2024`) are matched by name in the destination, at any depth, so the two folder structures do not need to be the same: `Takeout/Google Photos/Photos from 2024` in the source matches `Photos from 2024` in the destination. You can also give a subfolder of a working folder; its session file and report are found automatically. Each file is then looked for in the matching folder:

| Situation | What happens |
|---|---|
| Same name and same content | Deleted from the source, after one confirmation |
| Missing in the destination | You are asked whether to move it |
| Folder of files missing (e.g. `Photos from 2025`) | You are asked whether to move the whole folder, next to its sister folders in the destination |
| Same name but different content | You are asked whether to move it with a new name (`IMG_1_1.jpg`) |
| Photo already in the destination without its `.json` | The `.json` of the source can be moved next to it |

A file is never deleted just because the name matches: the content must be identical too. Every `.json` is deleted or moved together with its photo. A summary is shown before anything changes. Answer `a` to say yes to all the remaining questions. The result is added to the destination's report, and then you can continue with `2_` on the destination.

## Configuration

All settings live in `settings.py`, next to `merge_photos.py`, so you never need to edit the script itself. Each setting is described in the file, with its default value.

- If you delete a setting, or comment it out with `#`, its default value is used. Without `settings.py` the script runs with all the defaults.
- The values are checked at startup: a wrong value (for example a text where a number is expected) stops the script with a message saying which setting to fix.
- Unknown names, such as a misspelled setting, are reported and ignored.
- The menu and the report show which settings file was used.

| Setting | Default | Description |
|---|---|---|
| `DEFAULT_TIMEZONE` | `""` | Time zone used when there are no coordinates. Empty means this computer's time zone. |
| `DATE_TOLERANCE_SECONDS` | `60` | Below this difference two dates are considered equal. |
| `POSITION_TOLERANCE_METERS` | `100` | Below this distance two locations are considered equal. |
| `USE_DATE_IN_NAME` | `True` | Use the date in the file name as a double check. |
| `PHOTO_EXTENSIONS`, `VIDEO_EXTENSIONS` | common formats | File types whose metadata is processed. |
| `EDITED_SUFFIXES` | `-edited`, ... | Suffixes Google adds to edited copies. They depend on the language of the Google account. |
| `SHORTEN_NAMES` | `True` | Remove everything between the first and the last dot of file names. |
| `FIX_EXTENSIONS` | `True` | Rename images whose extension does not match the content (e.g. a JPEG named `.png`). |
| `PAUSE_BETWEEN_PHASES` | `True` | Pause at the end of phases 1 and 2. |
| `DESTINATION_NAME`, `DUPLICATES_FOLDER`, `INFO_FOLDER`, `REPORT_NAME`, `SESSION_NAME` | see `settings.py` | Names of the folder suggested on the Desktop, of the duplicates folder, of the folder for the report and the settings used, and of the working files. |
| `EXIFTOOL_VERSION` | `"13.50"` | ExifTool version downloaded when the installed one is missing or too old. |

## How Google Photos stores dates

Some background that helps when answering conflicts:

- **The `.json` stores an absolute instant in UTC, not a time zone.** For example, `photoTakenTime.timestamp` is seconds since 1970 (UTC). The local time has to be reconstructed, which is why the script looks up the time zone from the coordinates.
- **Google fixes the date once, when the file is uploaded,** and never recalculates it. If a file is later re-encoded (for example when the library is compressed to save storage), its internal date can change while the `.json` keeps the original one.
- **Messaging apps such as WhatsApp remove the original capture date.** For those files the best available date is usually when the file was received.
- **Pixel phones (`PXL_…`) write UTC time in the file name,** so the name-based double check does not apply to them.

## Safety

- The original export is only read, never modified.
- Nothing is written into the photos before you confirm the metadata summary.
- No file is ever overwritten: name clashes always get a `_1`, `_2`, ... suffix.
- Every decision is recorded in `_report.txt`. If you interrupt the script with Ctrl+C, it tells you how to resume.

## License

This project is released under the [MIT License](LICENSE). You are free to use, copy, modify and distribute it, including in other projects and for commercial purposes, as long as you keep the copyright and license notice. The software is provided "as is", without warranty of any kind.

## AI assistance

This project was developed with the assistance of [Claude](https://www.anthropic.com/claude), an AI model by Anthropic. The author defined the requirements and the behaviour of the script and tested it on real Google Takeout exports; Claude wrote most of the code and of the documentation, including this README.

## Disclaimer

This project is not affiliated with or endorsed by Google. Google Photos and Google Takeout are trademarks of Google LLC.
