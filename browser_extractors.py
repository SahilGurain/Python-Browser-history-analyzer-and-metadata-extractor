import configparser
import os
import platform
import shutil
import sqlite3
import tempfile
from datetime import datetime, timedelta

def get_brave_paths():
    system = platform.system()
    home = os.path.expanduser("~")
    if system == "Windows":
        user_data_roots = [os.path.join(home, "AppData", "Local", "BraveSoftware",
                                         "Brave-Browser", "User Data")]
        return _chromium_history_paths(user_data_roots)
    if system == "Darwin":
        user_data_roots = [os.path.join(home, "Library", "Application Support",
                                         "BraveSoftware", "Brave-Browser")]
        return _chromium_history_paths(user_data_roots)
    # Linux
    user_data_roots = [
        os.path.join(home, ".config", "BraveSoftware", "Brave-Browser"),
        os.path.join(home, "snap", "brave", "current", ".config", "BraveSoftware",
                     "Brave-Browser"),
        os.path.join(home, ".var", "app", "com.brave.Browser", "config", "BraveSoftware",
                     "Brave-Browser"),
    ]
    return _chromium_history_paths(user_data_roots)


def get_edge_paths():
    system = platform.system()
    home = os.path.expanduser("~")
    if system == "Windows":
        return [os.path.join(home, "AppData", "Local", "Microsoft", "Edge",
                              "User Data", "Default", "History")]
    if system == "Darwin":
        return [os.path.join(home, "Library", "Application Support",
                              "Microsoft Edge", "Default", "History")]
    # Linux
    return [os.path.join(home, ".config", "microsoft-edge", "Default", "History")]


def _chromium_history_paths(user_data_roots):
    paths = []
    for root in user_data_roots:
        default_path = os.path.join(root, "Default", "History")
        if default_path not in paths:
            paths.append(default_path)

        if not os.path.isdir(root):
            continue
        for entry in os.listdir(root):
            history_path = os.path.join(root, entry, "History")
            if os.path.isfile(history_path) and history_path not in paths:
                paths.append(history_path)
    return paths


def get_firefox_profile_paths():
    system = platform.system()
    home = os.path.expanduser("~")
    if system == "Windows":
        firefox_roots = [os.path.join(home, "AppData", "Roaming", "Mozilla", "Firefox")]
    elif system == "Darwin":
        firefox_roots = [os.path.join(home, "Library", "Application Support", "Firefox")]
    else:
        firefox_roots = [
            os.path.join(home, ".mozilla", "firefox"),
            os.path.join(home, ".config", "mozilla", "firefox"),
            os.path.join(home, "snap", "firefox", "common", ".mozilla", "firefox"),
            os.path.join(home, ".var", "app", "org.mozilla.firefox", ".mozilla", "firefox"),
            os.path.join(home, ".var", "app", "org.mozilla.firefox", "config", "mozilla", "firefox"),
        ]

    profile_dirs = set()
    for root in firefox_roots:
        profile_dirs.update(_firefox_profile_dirs(root))

    return sorted(
        os.path.join(profile_dir, "places.sqlite")
        for profile_dir in profile_dirs
        if os.path.isfile(os.path.join(profile_dir, "places.sqlite"))
    )


def _firefox_profile_dirs(firefox_root):
    profile_dirs = set()
    profiles_dir = os.path.join(firefox_root, "Profiles")

    if os.path.isdir(firefox_root):
        for entry in os.listdir(firefox_root):
            candidate = os.path.join(firefox_root, entry)
            if os.path.isdir(candidate):
                profile_dirs.add(candidate)

    if os.path.isdir(profiles_dir):
        for entry in os.listdir(profiles_dir):
            candidate = os.path.join(profiles_dir, entry)
            if os.path.isdir(candidate):
                profile_dirs.add(candidate)

    profiles_ini = os.path.join(firefox_root, "profiles.ini")
    if os.path.isfile(profiles_ini):
        parser = configparser.ConfigParser()
        parser.read(profiles_ini, encoding="utf-8")
        for section in parser.sections():
            if not section.startswith("Profile"):
                continue
            path = parser.get(section, "Path", fallback="")
            if not path:
                continue
            is_relative = parser.getint(section, "IsRelative", fallback=1)
            profile_dirs.add(os.path.join(firefox_root, path) if is_relative else path)

    return profile_dirs

def _copy_to_temp(db_path):
    tmp_dir = tempfile.mkdtemp(prefix="bha_")
    tmp_path = os.path.join(tmp_dir, os.path.basename(db_path))
    shutil.copy2(db_path, tmp_path)
    for ext in ("-wal", "-shm"):
        side_file = db_path + ext
        if os.path.exists(side_file):
            shutil.copy2(side_file, tmp_path + ext)
    return tmp_path


def chromium_time_to_datetime(chromium_time):
    if chromium_time is None:
        return None
    try:
        return datetime(1601, 1, 1) + timedelta(microseconds=chromium_time)
    except (OverflowError, OSError, ValueError):
        return None


def firefox_time_to_datetime(ff_time):
    if ff_time is None:
        return None
    try:
        return datetime(1970, 1, 1) + timedelta(microseconds=ff_time)
    except (OverflowError, OSError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------

def extract_chromium_history(db_path, source_name):
    entries = []
    tmp_path = _copy_to_temp(db_path)
    try:
        with sqlite3.connect(tmp_path) as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT url, title, visit_count, last_visit_time
                FROM urls
                ORDER BY last_visit_time DESC
                """
            )
            for url, title, visit_count, last_visit_time in cur.fetchall():
                entries.append({
                    "source": source_name,
                    "url": url,
                    "title": title or "",
                    "visit_count": visit_count or 0,
                    "last_visit": chromium_time_to_datetime(last_visit_time),
                })
    finally:
        shutil.rmtree(os.path.dirname(tmp_path), ignore_errors=True)
    return entries

def extract_firefox_history(db_path):
    entries = []
    tmp_path = _copy_to_temp(db_path)
    try:
        with sqlite3.connect(tmp_path) as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT url, title, visit_count, last_visit_date
                FROM moz_places
                WHERE last_visit_date IS NOT NULL
                ORDER BY last_visit_date DESC
                """
            )
            for url, title, visit_count, last_visit_date in cur.fetchall():
                entries.append({
                    "source": "Firefox",
                    "url": url,
                    "title": title or "",
                    "visit_count": visit_count or 0,
                    "last_visit": firefox_time_to_datetime(last_visit_date),
                })
    finally:
        shutil.rmtree(os.path.dirname(tmp_path), ignore_errors=True)
    return entries


def get_all_history(browsers=("Brave", "Edge", "Firefox")):
    all_entries = []
    errors = []

    if "Brave" in browsers:
        found = False
        for path in get_brave_paths():
            if os.path.isfile(path):
                found = True
                try:
                    all_entries.extend(extract_chromium_history(path, "Brave"))
                except Exception as e:
                    errors.append(f"Brave ({path}): {e}")
        if not found:
            errors.append("Brave history file not found on this system.")

    if "Edge" in browsers:
        found = False
        for path in get_edge_paths():
            if os.path.isfile(path):
                found = True
                try:
                    all_entries.extend(extract_chromium_history(path, "Edge"))
                except Exception as e:
                    errors.append(f"Edge ({path}): {e}")
        if not found:
            errors.append("Edge history file not found on this system.")

    if "Firefox" in browsers:
        ff_paths = get_firefox_profile_paths()
        if not ff_paths:
            errors.append("No Firefox profile found on this system.")
        for path in ff_paths:
            try:
                all_entries.extend(extract_firefox_history(path))
            except Exception as e:
                errors.append(f"Firefox ({path}): {e}")

    return all_entries, errors