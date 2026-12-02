# ============================================================
#  Settings for merge_photos.py
#  SPDX-License-Identifier: MIT  (see the LICENSE file)
#
#  Change the values here instead of editing merge_photos.py.
#  Keep this file in the same folder as merge_photos.py.
#
#  If you delete a setting (or put a # in front of it), its default
#  value is used. The default is shown in brackets in each description.
# ============================================================


# ---------------------- Dates and time zones ----------------------

# Time zone used when neither the photo nor its .json has coordinates.
# Empty = this computer's time zone. Examples: "Europe/London",
# "America/New_York", "Asia/Tokyo".  [default: ""]
DEFAULT_TIMEZONE = ""

# Below this difference (in seconds) the date of the photo and the date
# of the .json are considered equal.  [default: 60]
DATE_TOLERANCE_SECONDS = 60

# Below this distance (in meters) the location of the photo and the
# location of the .json are considered equal.  [default: 100]
POSITION_TOLERANCE_METERS = 100

# If the date and time in the file name (e.g. IMG_20230615_143000.jpg)
# match those of the photo or of the .json (double check), the date in
# the name is used without asking. WhatsApp files are always excluded:
# the date in their name is the date they were shared.  [default: True]
USE_DATE_IN_NAME = True


# ---------------------- Files ----------------------

# File types whose metadata is read and written. Other files are only
# copied and moved.
# [default: ".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp"]
PHOTO_EXTENSIONS = (".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp")
# [default: ".mp4", ".mov", ".m4v", ".3gp"]
VIDEO_EXTENSIONS = (".mp4", ".mov", ".m4v", ".3gp")

# Suffix Google adds to edited copies (e.g. IMG_1234-edited.jpg), which
# have no .json of their own and use the one of the original photo.
# It depends on the language of the Google account: add yours if missing.
# [default: "-edited", "-modificato", "-bearbeitet", "-modifié"]
EDITED_SUFFIXES = ("-edited", "-modificato", "-bearbeitet", "-modifié")

# Remove from file names everything between the first and the last dot:
# Screenshot_..._com.example.app.jpg -> Screenshot_..._com.jpg
# [default: True]
SHORTEN_NAMES = True

# Fix image extensions that do not match the content, e.g. a JPEG file
# called .png (it happens with pictures compressed by Google Photos).
# Without the fix, the metadata cannot be written into those files.
# [default: True]
FIX_EXTENSIONS = True


# ---------------------- Folders and working files ----------------------

# Name of the destination folder suggested on the Desktop.
# [default: "All Photos"]
DESTINATION_NAME = "All Photos"

# Folder, inside the destination, where duplicate names are set aside.
# [default: "Duplicate names"]
DUPLICATES_FOLDER = "Duplicate names"

# Folder, inside the destination, where the report and a copy of the
# settings used are moved when the work is finished, so that only photos
# and videos stay in the main folder.  [default: "_Merge info"]
INFO_FOLDER = "_Merge info"

# Report written in the destination folder.  [default: "_report.txt"]
REPORT_NAME = "_report.txt"

# File that remembers the completed phases between sessions. Do not
# change it while a job is in progress, or the job cannot be resumed.
# [default: "_session.json"]
SESSION_NAME = "_session.json"


# ---------------------- Behaviour ----------------------

# At the end of phases 1 and 2, stop and ask whether to continue.
# [default: True]
PAUSE_BETWEEN_PHASES = True

# ExifTool version downloaded when the installed one is missing or too
# old (12.78 or newer is needed).  [default: "13.50"]
EXIFTOOL_VERSION = "13.50"
