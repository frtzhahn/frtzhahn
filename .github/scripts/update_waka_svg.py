#!/usr/bin/env python3
"""
update_waka_svg.py
Generates the Pure Native animated SVG GitHub profile widget (profile.svg).

Features:
  - Switchable banner themes controlled by .github/scripts/theme.json:
      * "dev_room": Cozy animated dev room with orbiting Sun & upright Crescent Moon,
        sun-tracking window light beams, Mocha & Latte plushies, attachable warm
        under-shelf work lamp, gunmetal PC tower with CachyOS decal & fast-forwarded
        time-lapse Pomodoro timer, 3-pane split tmux streaming agents, grounded
        back-view dev with 2-beat realistic coffee sip, and orange tabby window routine.
      * "scenery": Standalone mountain, pine grove, hilltop cabin, and reflective lake
        banner driven by the same smooth 20s rotating-clock Sun & Moon loop.
      * "sugarcubs_chick": 10s 30fps 2x Retina animated WebP banner (01:35-01:45)
        stacked above the pure-SVG telemetry deck (profile_stats.svg).
      * "sugarcubs_cozy": 10s 30fps 2x Retina animated WebP banner (03:05-03:15)
        stacked above the pure-SVG telemetry deck (profile_stats.svg).
  - Pure native SVG + CSS @keyframes (zero <foreignObject>, zero JS, iOS WebKit hardened).
  - 3-tier resilient icon resolver:
      1. Local .github/scripts/icon_cache.json (auto-brightened for #0D0E10)
      2. Automatic CDN fetch (Simple Icons) on cache miss during CI, auto-brightened
         when dark and persisted back to icon_cache.json
      3. Built-in monochrome fallback icon (</>)
  - Balanced 2-column responsive telemetry deck (Tier 2B, large mobile-friendly typography):
      * Left Col: LANGUAGES FOR 7 DAYS + MY WORKING SPACE (single-column collision-proof list)
      * Right Col: GITHUB STATS (2-line sans KPI labels) + CODING METRICS + CURRENTLY WORKING ON + live WakaTime ENVIRONMENT
"""

import argparse
import base64
import html
import json
import math
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, "..", ".."))
THEME_CONFIG_PATH = os.path.join(SCRIPT_DIR, "theme.json")
ICON_CACHE_PATH = os.path.join(SCRIPT_DIR, "icon_cache.json")
SKILLS_PATH = os.path.join(SCRIPT_DIR, "skills.json")
GH_STATS_CACHE_PATH = os.path.join(SCRIPT_DIR, "github_stats.json")
README_PATH = os.path.join(REPO_ROOT, "README.md")

WEBP_THEMES = {
    "sugarcubs_chick": "./.github/assets/sugarcubs_chick.webp",
    "sugarcubs_cozy": "./.github/assets/sugarcubs_cozy.webp",
}
ALL_THEMES = ("dev_room", "scenery", "sugarcubs_chick", "sugarcubs_cozy")

# Fallback snapshot seeded from the latest live WakaTime run (used only when stats.json
# is absent during local runs; GitHub Actions always provides a fresh stats.json).
DEFAULT_WAKATIME_SNAPSHOT = {
    "languages": [
        {"name": "Other", "percent": 63.6},
        {"name": "Markdown", "percent": 34.3},
        {"name": "conf", "percent": 1.2},
        {"name": "Vim Script", "percent": 0.8},
    ],
    "editors": [
        {"name": "Antigravity CLI"},
        {"name": "Obsidian"},
        {"name": "Neovim"},
        {"name": "Antigravity"},
    ],
    "operating_systems": [
        {"name": "Linux"},
    ],
    "projects": [
        {"name": "frtzhahn"},
        {"name": "encours"},
        {"name": "Unknown Project"},
        {"name": "mocha"},
    ],
    "human_readable_total_including_other_language": "4 hrs 11 mins",
    "human_readable_daily_average_including_other_language": "50 mins",
}

# Crisp 5x7 Pixel Bitmap Font (FRTZHAHN display wordmark)
FONT_5X7 = {
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "F": ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
    "H": ["10001", "10001", "10001", "11111", "10001", "10001", "10001"],
    "N": ["10001", "11001", "10101", "10011", "10001", "10001", "10001"],
    "R": ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
    "T": ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
    "Z": ["11111", "00001", "00010", "00100", "01000", "10000", "11111"],
    " ": ["000", "000", "000", "000", "000", "000", "000"],
}


def bitmap_wordmark_path(text, x0, y0, scale=3, letter_gap=1):
    paths = []
    cx = x0
    for ch in text.upper():
        glyph = FONT_5X7.get(ch, FONT_5X7[" "])
        gw = len(glyph[0])
        for r, row in enumerate(glyph):
            c = 0
            while c < gw:
                if row[c] == "1":
                    c0 = c
                    while c < gw and row[c] == "1":
                        c += 1
                    paths.append(
                        f"M{cx + c0 * scale} {y0 + r * scale}"
                        f"h{(c - c0) * scale}v{scale}h-{(c - c0) * scale}Z"
                    )
                else:
                    c += 1
        cx += (gw + letter_gap) * scale
    return "".join(paths)


# ---------------------------------------------------------------------------
# Compact Run-Length Pixel Canvas Compiler
# ---------------------------------------------------------------------------
class PixelCanvas:
    def __init__(self, cols, rows):
        self.cols = cols
        self.rows = rows
        self.grid = [[None] * cols for _ in range(rows)]

    def px(self, x, y, color):
        if 0 <= x < self.cols and 0 <= y < self.rows:
            self.grid[y][x] = color

    def rect(self, x, y, w, h, color):
        x0, x1 = max(0, x), min(self.cols, x + w)
        for yy in range(max(0, y), min(self.rows, y + h)):
            row = self.grid[yy]
            for xx in range(x0, x1):
                row[xx] = color

    def sprite(self, x0, y0, lines, palette):
        for dy, line in enumerate(lines):
            for dx, ch in enumerate(line):
                if ch in palette:
                    self.px(x0 + dx, y0 + dy, palette[ch])

    def line(self, x0, y0, x1, y1, color):
        dx = abs(x1 - x0)
        dy = -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        x, y = x0, y0
        while True:
            self.px(x, y, color)
            if x == x1 and y == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x += sx
            if e2 <= dx:
                err += dx
                y += sy

    def to_svg_paths(self, scale=2, ox=0, oy=0):
        by_color = {}
        for y in range(self.rows):
            row = self.grid[y]
            x = 0
            while x < self.cols:
                c = row[x]
                if c is not None:
                    x0 = x
                    while x < self.cols and row[x] == c:
                        x += 1
                    by_color.setdefault(c, []).append(
                        f"M{ox + x0 * scale} {oy + y * scale}"
                        f"h{(x - x0) * scale}v{scale}h-{(x - x0) * scale}Z"
                    )
                else:
                    x += 1
        return "\n".join(
            f'<path d="{"".join(segs)}" fill="{c}" shape-rendering="crispEdges"/>'
            for c, segs in by_color.items()
        )


def build_sky_bands_svg(x, y, w, h, colors):
    bh = h / len(colors)
    out = []
    for i, c in enumerate(colors):
        yy = int(round(y + i * bh))
        ny = int(round(y + (i + 1) * bh))
        out.append(
            f'<rect x="{x}" y="{yy}" width="{w}" height="{ny - yy}" '
            f'fill="{c}" shape-rendering="crispEdges"/>'
        )
    return "\n        ".join(out)


# ---------------------------------------------------------------------------
# 3-Tier Resilient Icon Resolver (Cache -> Simple Icons CDN -> Fallback)
# ---------------------------------------------------------------------------
def b64_svg(svg_str):
    return "data:image/svg+xml;base64," + base64.b64encode(svg_str.encode("utf-8")).decode("ascii")


FALLBACK_ICON_URI = b64_svg(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke="#8b909a" stroke-width="2.2" stroke-linecap="square">'
    '<polyline points="8 7 3 12 8 17"/>'
    '<polyline points="16 7 21 12 16 17"/>'
    '<line x1="14" y1="5" x2="10" y2="19"/>'
    "</svg>"
)

ICON_ALIASES = {
    "antigravity cli": "antigravity",
    "vs code": "vscode",
    "visual studio code": "vscode",
    "code": "vscode",
    "intellij": "idea",
    "intellij idea": "idea",
    "html": "html5",
    "js": "javascript",
    "jsx": "react",
    "ts": "typescript",
    "tsx": "typescript",
    "py": "python",
    "sh": "bash",
    "shell": "bash",
    "shell script": "bash",
    "bash": "gnubash",
    "windows": "windows 10",
    "windows 11": "windows 10",
    "mac": "macos",
    "darwin": "macos",
    "arch": "arch wsl",
    "arch linux": "arch wsl",
    "cachy": "cachyos",
    "c++": "cplusplus",
    "cpp": "cplusplus",
    "c#": "csharp",
    "cs": "csharp",
    "yml": "yaml",
    "md": "markdown",
    "tex": "latex",
    "jupyter notebook": "jupyter",
}

SIMPLE_ICONS_SLUGS = {
    "python": "python",
    "typescript": "typescript",
    "rust": "rust",
    "go": "go",
    "golang": "go",
    "lua": "lua",
    "cplusplus": "cplusplus",
    "csharp": "dotnet",
    "php": "php",
    "ruby": "ruby",
    "swift": "swift",
    "kotlin": "kotlin",
    "dart": "dart",
    "flutter": "flutter",
    "react": "react",
    "vue": "vuedotjs",
    "svelte": "svelte",
    "json": "json",
    "yaml": "yaml",
    "toml": "toml",
    "docker": "docker",
    "dockerfile": "docker",
    "sql": "postgresql",
    "mysql": "mysql",
    "sqlite": "sqlite",
    "gnubash": "gnubash",
    "zsh": "zsh",
    "macos": "apple",
    "ios": "apple",
    "ubuntu": "ubuntu",
    "fedora": "fedora",
    "debian": "debian",
    "nixos": "nixos",
    "zed": "zedindustries",
    "emacs": "gnuemacs",
    "sublime text": "sublimetext",
    "cursor": "cursor",
    "windsurf": "windsurf",
    "latex": "latex",
    "zig": "zig",
    "haskell": "haskell",
    "elixir": "elixir",
    "scss": "sass",
    "sass": "sass",
    "tailwind": "tailwindcss",
    "nodejs": "nodedotjs",
    "node": "nodedotjs",
    "cmake": "cmake",
    "makefile": "gnu",
    "make": "gnu",
    "jupyter": "jupyter",
}


def _hex_luminance(hex_color):
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return 128.0
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    except ValueError:
        return 128.0


def normalize_svg_for_dark_bg(raw_svg):
    """Brightens dark or uncolored SVG fills so icons read crisply on #0D0E10."""
    raw = raw_svg.strip()
    if "<svg" not in raw:
        return None
    # Replace dark hex fills (< 75 luminance) with clean warm off-white
    def _brighten_match(m):
        prefix, col = m.group(1), m.group(2)
        if _hex_luminance(col) < 75.0:
            return f"{prefix}#D8D6CF"
        return m.group(0)

    raw = re.sub(r'(fill\s*=\s*["\'])(#[0-9a-fA-F]{3,6})(?=["\'])', _brighten_match, raw)
    # If <svg> has no fill attribute at all (defaults to black in SVG), set crisp #D8D6CF
    svg_open = re.search(r"<svg\b[^>]*>", raw)
    if svg_open and "fill=" not in svg_open.group(0) and "fill=" not in raw:
        raw = raw.replace("<svg", '<svg fill="#D8D6CF"', 1)
    return raw


class IconResolver:
    def __init__(self, cache_path=ICON_CACHE_PATH, skills_path=SKILLS_PATH, allow_fetch=True):
        self.cache_path = cache_path
        self.allow_fetch = allow_fetch
        self.dirty = False
        self.icons = {}

        if os.path.exists(skills_path):
            try:
                raw_skills = json.load(open(skills_path, "r", encoding="utf-8"))
                for group in raw_skills.values():
                    for item in group:
                        self.icons[item["name"].strip().lower()] = item["icon"]
            except Exception as e:
                print(f"Warning: failed reading skills.json ({e})", file=sys.stderr)

        if os.path.exists(cache_path):
            try:
                cached = json.load(open(cache_path, "r", encoding="utf-8"))
                if isinstance(cached, dict):
                    self.icons.update({k.lower(): v for k, v in cached.items()})
            except Exception as e:
                print(f"Warning: failed reading icon_cache.json ({e})", file=sys.stderr)

        self.icons.setdefault("other", FALLBACK_ICON_URI)

    def _fetch_remote_icon(self, key):
        slug = SIMPLE_ICONS_SLUGS.get(key)
        if not slug:
            slug = re.sub(r"[^a-z0-9]", "", key)
        if not slug or len(slug) < 2:
            return None

        url = f"https://cdn.simpleicons.org/{slug}"
        req = urllib.request.Request(url, headers={"User-Agent": "frtzhahn-profile-widget/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status != 200:
                    return None
                raw = resp.read().decode("utf-8", errors="ignore")
                normalized = normalize_svg_for_dark_bg(raw)
                if not normalized:
                    return None
                ET.fromstring(normalized)
                return b64_svg(normalized)
        except (urllib.error.URLError, ET.ParseError, TimeoutError, OSError):
            return None

    def resolve(self, name):
        key = name.strip().lower()
        if not key:
            return self.icons["other"]
        if key in self.icons:
            return self.icons[key]

        alias = ICON_ALIASES.get(key)
        if alias and alias in self.icons:
            return self.icons[alias]

        # Partial substring checks for common families
        if "antigravity" in key and "antigravity" in self.icons:
            return self.icons["antigravity"]
        if "windows" in key and "windows 10" in self.icons:
            return self.icons["windows 10"]
        if "cachy" in key and "cachyos" in self.icons:
            return self.icons["cachyos"]
        if "arch" in key and "arch wsl" in self.icons:
            return self.icons["arch wsl"]
        if "linux" in key and "linux" in self.icons:
            return self.icons["linux"]
        if "nvim" in key and "neovim" in self.icons:
            return self.icons["neovim"]

        # Tier 2: Auto-fetch from Simple Icons CDN and cache locally for CI persistence
        if self.allow_fetch:
            lookup_key = alias or key
            fetched = self._fetch_remote_icon(lookup_key)
            if fetched:
                self.icons[key] = fetched
                self.dirty = True
                return fetched

        return self.icons["other"]

    def save_if_dirty(self):
        if not self.dirty:
            return
        try:
            ordered = dict(sorted(self.icons.items()))
            with open(self.cache_path, "w", encoding="utf-8") as f:
                json.dump(ordered, f, indent=2)
                f.write("\n")
        except Exception as e:
            print(f"Warning: failed persisting icon_cache.json ({e})", file=sys.stderr)


# ---------------------------------------------------------------------------
# Theme Config & Live Data Loaders
# ---------------------------------------------------------------------------
def load_theme_name(cli_override=None):
    if cli_override:
        return cli_override.strip().lower()
    if os.path.exists(THEME_CONFIG_PATH):
        try:
            cfg = json.load(open(THEME_CONFIG_PATH, "r", encoding="utf-8"))
            name = str(cfg.get("banner_theme", "dev_room")).strip().lower()
            if name in ALL_THEMES:
                return name
            print(f"Warning: unknown banner_theme '{name}' in theme.json; defaulting to dev_room", file=sys.stderr)
        except Exception as e:
            print(f"Warning: failed reading theme.json ({e}); defaulting to dev_room", file=sys.stderr)
    return "dev_room"


def fetch_github_stats(username="frtzhahn"):
    """Fetches PR, issue, and commit streak metrics from GitHub GraphQL API with cache fallback."""
    defaults = {
        "pr_pct": 80.0,
        "pr_str": "80% (Merged)",
        "issue_pct": 100.0,
        "issue_str": "100% (Closed)",
        "streak_pct": 5.2,
        "streak_str": "5.2% (Goal: 365)",
        "streak_days": 19,
    }

    if os.path.exists(GH_STATS_CACHE_PATH):
        try:
            cached = json.load(open(GH_STATS_CACHE_PATH, "r", encoding="utf-8"))
            if isinstance(cached, dict):
                defaults.update(cached)
        except Exception:
            pass

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        try:
            proc = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=2)
            if proc.returncode == 0 and proc.stdout.strip():
                token = proc.stdout.strip()
        except Exception:
            pass

    if not token:
        return defaults

    query = """
    query($login: String!) {
      user(login: $login) {
        pullRequests(first: 1) { totalCount }
        mergedPRs: pullRequests(states: [MERGED], first: 1) { totalCount }
        issues(first: 1) { totalCount }
        closedIssues: issues(states: [CLOSED], first: 1) { totalCount }
        contributionsCollection {
          contributionCalendar {
            weeks {
              contributionDays {
                contributionCount
                date
              }
            }
          }
        }
      }
    }
    """
    req_data = json.dumps({"query": query, "variables": {"login": username}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=req_data,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "frtzhahn-profile-widget",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            user = res.get("data", {}).get("user", {})
            if not user:
                return defaults

            total_prs = user.get("pullRequests", {}).get("totalCount", 0)
            merged_prs = user.get("mergedPRs", {}).get("totalCount", 0)
            pr_pct = round((merged_prs / total_prs) * 100, 1) if total_prs > 0 else defaults["pr_pct"]
            pr_str = f"{int(pr_pct) if float(pr_pct).is_integer() else pr_pct}% (Merged)"

            total_issues = user.get("issues", {}).get("totalCount", 0)
            closed_issues = user.get("closedIssues", {}).get("totalCount", 0)
            issue_pct = round((closed_issues / total_issues) * 100, 1) if total_issues > 0 else defaults["issue_pct"]
            issue_str = f"{int(issue_pct) if float(issue_pct).is_integer() else issue_pct}% (Closed)"

            weeks = user.get("contributionsCollection", {}).get("contributionCalendar", {}).get("weeks", [])
            days = []
            for w in weeks:
                for d in w.get("contributionDays", []):
                    days.append((d.get("date"), d.get("contributionCount", 0)))
            days.sort(key=lambda x: x[0])

            streak = 0
            if days:
                rev_days = list(reversed(days))
                if rev_days and rev_days[0][1] == 0:
                    rev_days = rev_days[1:]
                for _, count in rev_days:
                    if count > 0:
                        streak += 1
                    else:
                        break

            streak_days = streak if streak > 0 else defaults.get("streak_days", 0)
            streak_pct = min(round((streak_days / 365.0) * 100, 1), 100.0) if streak_days > 0 else defaults["streak_pct"]
            streak_str = f"{int(streak_pct) if float(streak_pct).is_integer() else streak_pct}% (Goal: 365)"

            stats_result = {
                "pr_pct": pr_pct,
                "pr_str": pr_str,
                "issue_pct": issue_pct,
                "issue_str": issue_str,
                "streak_pct": streak_pct,
                "streak_str": streak_str,
                "streak_days": streak_days,
            }
            try:
                with open(GH_STATS_CACHE_PATH, "w", encoding="utf-8") as f:
                    json.dump(stats_result, f, indent=2)
                    f.write("\n")
            except Exception:
                pass
            return stats_result
    except Exception as e:
        print(f"Warning: GitHub GraphQL fetch failed ({e}); using cached metrics.", file=sys.stderr)
        return defaults


def load_wakatime_stats(stats_file=None):
    """Loads WakaTime stats from stats.json, falling back cleanly to latest snapshot."""
    candidates = [stats_file] if stats_file else [
        os.path.join(REPO_ROOT, "stats.json"),
        "stats.json",
    ]
    for path in candidates:
        if path and os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                    if isinstance(raw, dict) and "data" in raw:
                        return raw["data"]
                    if isinstance(raw, dict) and "languages" in raw:
                        return raw
            except Exception as e:
                print(f"Warning: failed to load {path}: {e}", file=sys.stderr)
    return DEFAULT_WAKATIME_SNAPSHOT


def format_duration_compact(raw_str, per_day=False):
    """Converts WakaTime human strings like '1 hr 26 mins' into crisp '1h 26m' / '21m/d'."""
    text = (raw_str or "").strip()
    if not text:
        return "0m/d" if per_day else "0m"
    hrs = re.search(r"(\d+)\s*hrs?", text)
    mins = re.search(r"(\d+)\s*mins?", text)
    secs = re.search(r"(\d+)\s*secs?", text)
    parts = []
    if hrs and int(hrs.group(1)) > 0:
        parts.append(f"{int(hrs.group(1))}h")
    if mins and int(mins.group(1)) > 0:
        parts.append(f"{int(mins.group(1))}m")
    if not parts:
        if secs and int(secs.group(1)) > 0:
            parts.append(f"{int(secs.group(1))}s")
        else:
            parts.append("0m")
    out = " ".join(parts)
    return f"{out}/d" if per_day else out


def truncate_label(text, max_chars):
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + "…"


# ---------------------------------------------------------------------------
# BANNER THEME 1: COZY DEV ROOM (v13 Final Handcrafted Pixel Art)
# ---------------------------------------------------------------------------
def build_dev_room_banner():
    COLS, ROWS, S = 420, 94, 2
    WX, WY, WW, WH = 296, 10, 76, 40

    room = PixelCanvas(COLS, ROWS)

    # Dark indigo-slate brick bedroom wall
    for y in range(0, 56):
        for x in range(120, COLS):
            if WX <= x < WX + WW and WY <= y < WY + WH:
                continue
            is_h = (y % 8 == 0)
            is_v = ((x + (8 if (y // 8) % 2 else 0)) % 16 == 0)
            room.px(x, y, "#161B2A" if (is_h or is_v) else "#1C2235")

    # Ceiling trim and lower wood wainscoting
    room.rect(120, 0, COLS - 120, 2, "#262B3F")
    room.rect(120, 2, COLS - 120, 1, "#121521")
    room.rect(120, 55, COLS - 120, 1, "#33384D")
    room.rect(120, 56, COLS - 120, 1, "#1E2232")
    room.rect(120, 57, COLS - 120, 12, "#171A26")
    for px_p in range(132, COLS - 8, 22):
        room.rect(px_p, 59, 16, 8, "#1E2233")
        room.rect(px_p + 1, 60, 14, 6, "#151824")

    # Hanging Wooden Chess Board
    room.rect(158, 5, 26, 26, "#4D3329")
    room.rect(159, 6, 24, 24, "#6B483A")
    room.rect(160, 7, 22, 22, "#2C1D18")
    room.rect(161, 8, 20, 20, "#3D2820")
    for r in range(8):
        for c in range(8):
            sq_col = "#DFD3BA" if (r + c) % 2 == 0 else "#6B4A3B"
            room.rect(163 + c * 2, 10 + r * 2, 2, 2, sq_col)
    for pcx, pcy, pcol in [
        (163, 10, "#1C1618"), (171, 10, "#1C1618"), (175, 14, "#1C1618"),
        (165, 22, "#FFFBF2"), (169, 18, "#FFFBF2"), (173, 22, "#FFFBF2"),
    ]:
        room.px(pcx, pcy, pcol)
    room.rect(170, 3, 2, 2, "#C49E5A")
    room.px(169, 4, "#8A6D3B")
    room.px(172, 4, "#8A6D3B")

    # Floating Wall Shelf + Attachable Under-Shelf Warm Work Lamp
    room.rect(195, 26, 92, 1, "#7D5949")
    room.rect(195, 27, 92, 2, "#543B31")
    room.rect(195, 29, 92, 1, "#111420")
    room.rect(201, 29, 3, 4, "#3B2B29")
    room.rect(278, 29, 3, 4, "#3B2B29")

    room.rect(208, 29, 41, 1, "#3A4259")
    room.rect(209, 30, 39, 1, "#252B3B")
    room.px(208, 30, "#4F5A78")
    room.px(248, 30, "#4F5A78")

    # Shelf books
    room.rect(198, 17, 4, 9, "#5E7B94"); room.rect(199, 19, 2, 1, "#A0BDD4")
    room.rect(202, 15, 4, 11, "#945258"); room.rect(203, 18, 2, 1, "#CC8389")
    room.rect(206, 18, 4, 8, "#5D8065"); room.rect(207, 20, 2, 1, "#94BA9C")
    room.rect(210, 21, 7, 5, "#B08D57"); room.rect(210, 23, 7, 1, "#DFBF88")

    # Mocha Plushie (gazing warmly right toward Latte)
    room.sprite(220, 8, [
        "..OOO.......OOO...", ".OWWWO.....OWWWO..", "OOWWMOOOOOOOMWWOO.",
        "OWWMMMMMMMMMMMWWO.", "OOMMMWWMMWWMMMMOO.", ".OMMMMWWWMMMMMMO..",
        ".OMMMMMMMMMMMMMO..", ".OMMMMMMMMMMMMMO..", ".OMMMMEEMMMMEEMO..",
        ".OMMMMEEMMMMEEMO..", ".OMMPPMMWWWMPPMO..", "..OMMMMMWWWMMMO...",
        "...OOOOOOOOOOO....", "..OMMMWWWWMMMO....", ".OMMMWWWWWWMMMO...",
        ".OMMMWWWWWWMMMO...", "..OOMMMWWMMMOO....", "...OOO....OOO.....",
    ], {"O": "#614935", "M": "#C7C0A3", "W": "#F7F4EC", "P": "#EBAAAA", "E": "#332217"})
    room.px(227, 16, "#FFFFFF")
    room.px(233, 16, "#FFFFFF")
    room.px(229, 18, "#523526")

    # Latte Plushie (gazing warmly left toward Mocha)
    room.sprite(240, 8, [
        "..ooo.......ooo...", ".owwwo.....owwwo..", "oowwlooooooBBwwoo.",
        "owwllllllllbBBbwo.", "oollwwlwwllBBBBoo.", ".olllwwwllbbBBbo..",
        ".olllllllllbBbo...", ".ollllllllllllo...", ".olEEllllEEllllo..",
        ".olEEllllEEllllo..", ".olpplllllllpplo..", "..ollllllllllo....",
        "...ooooooooooo....", "..olllwwwwlllo....", ".olllwwwwwwlllo...",
        ".olllwwwwwwlllo...", "..oolllwwllloo....", "...ooo....ooo.....",
    ], {
        "o": "#754B50", "l": "#F7D9DD", "w": "#FFF9FA", "p": "#F09CA6",
        "E": "#3B2226", "B": "#EE687B", "b": "#BF4256",
    })
    room.px(243, 16, "#FFFFFF")
    room.px(249, 16, "#FFFFFF")
    room.px(246, 18, "#6E3B42")
    room.px(247, 18, "#6E3B42")
    room.px(253, 12, "#FFA8B5")

    # Trailing shelf succulent
    room.sprite(267, 19, [
        "....GG..GG....", "..GGLGGGLGG...", ".GLGGGGLGGLG..", "..GGLGGGLGG...",
        "...PPPPPPP....", "..PDDDDDDDP...", "...PPPPPPP..GG", "....PPPPP....GL",
        ".............GG", "..............G",
    ], {"G": "#3A6E47", "L": "#65A86E", "P": "#B56A4E", "D": "#8A4D38"})

    # Framed Van Gogh Starry Night pixel painting
    room.rect(258, 33, 30, 21, "#4A3425")
    room.rect(259, 34, 28, 19, "#9E7A44")
    room.rect(260, 35, 26, 17, "#241913")
    room.sprite(261, 36, [
        "DDBBccBBDDBBccBBDDyyYYyD", "DBcWWccBBDcWWcBBDyYWWYYD", "DBBccBccBBBBccBBDyYWYyyD",
        "DDtBBBBccWWcccBBDDyyYYyD", "DtttBBcWWccWWccBBDDBBccD", "DtttBBccBBccBBccBcWWccBD",
        "DDtttBBBccBBccBBBccBccBD", "DttttDDccWWcccBByyBBBBB.", "DttttDBBccBBccByWWyBBBD.",
        "DtttttDBBBBccBBByyBBMMMD", "DtttttDMMMMMBBBMMMMMMMDD", "DtttttDMMvvMMvMMvMMvMMDD",
        "DttttttDvvvovvovvvovvvDD", "DttttttDvvvvvvvovvvvvvDD", "DtttttttDvvvvvvvvvvvvvDD",
    ], {
        "D": "#152754", "B": "#24478F", "c": "#598DC7", "W": "#E8F0FA",
        "y": "#D9A84E", "Y": "#F7D96A", "t": "#0E171D", "M": "#1B2E4F",
        "v": "#162038", "o": "#F2C66D", ".": "#152754",
    })
    room.rect(272, 31, 2, 2, "#B89352")

    # Recessed Window Frame and Bay Sill
    room.rect(292, 6, 84, 48, "#2C2636")
    room.rect(294, 8, 80, 44, "#40374C")
    room.rect(WX, WY, WW, WH, None)
    room.rect(292, 50, 84, 1, "#735648")
    room.rect(289, 51, 90, 3, "#5C4338")
    room.rect(289, 54, 90, 2, "#362722")

    # Crossed Badminton Rackets and Shuttlecock
    room.sprite(384, 9, [
        "..RRRR..", ".RssssR.", "RssSSssR", "RsSssSsR",
        "RssSSssR", "RsSssSsR", ".RssssR.", "..RRRR..",
    ], {"R": "#6AA8C7", "s": "#2A3548", "S": "#5C6E8A"})
    room.line(391, 17, 405, 31, "#8A95AB")
    room.line(405, 31, 410, 36, "#D96B5E")
    room.line(404, 32, 409, 37, "#A84A40")

    room.sprite(402, 9, [
        "..GGGG..", ".GssssG.", "GssSSssG", "GsSssSsG",
        "GssSSssG", "GsSssSsG", ".GssssG.", "..GGGG..",
    ], {"G": "#D9A862", "s": "#2A3548", "S": "#5C6E8A"})
    room.line(403, 17, 389, 31, "#8A95AB")
    room.line(389, 31, 384, 36, "#4A566E")
    room.line(390, 32, 385, 37, "#2E3647")

    room.sprite(
        395, 35,
        ["W.W.W", ".WWW.", ".WWW.", "..R..", "..CC."],
        {"W": "#EDEAE1", "R": "#D95D5D", "C": "#D6C5A5"},
    )

    # Desk Surface, Legs, and Grounded Under-Desk Floor Plane
    room.rect(145, 68, COLS - 145, 2, "#785748")
    room.rect(145, 70, COLS - 145, 4, "#543B31")
    room.rect(145, 74, COLS - 145, 2, "#32221D")
    room.rect(145, 76, COLS - 145, 18, "#12141E")
    room.rect(145, 89, COLS - 145, 1, "#1E2233")
    room.rect(145, 90, COLS - 145, 4, "#171822")
    room.rect(145, 92, COLS - 145, 1, "#12131C")
    room.rect(152, 76, 5, 17, "#2A1F1C")
    room.rect(152, 93, 5, 1, "#1B1413")
    room.rect(411, 76, 5, 17, "#2A1F1C")
    room.rect(411, 93, 5, 1, "#1B1413")
    room.rect(198, 68, 76, 2, "#242938")

    # Brushed Gunmetal PC Tower with Dual Front Intake Fans, Tempered Glass, and CachyOS Decal
    room.rect(159, 42, 37, 26, "#0D101A")
    room.rect(160, 42, 35, 25, "#323A4F")
    room.rect(161, 42, 33, 1, "#556282")
    room.rect(160, 43, 1, 24, "#444F6B")
    room.rect(194, 43, 1, 24, "#232938")
    room.rect(162, 67, 5, 1, "#454F69")
    room.rect(188, 67, 5, 1, "#454F69")
    room.rect(162, 44, 8, 22, "#191E2B")
    room.rect(163, 44, 6, 2, "#283042")
    room.px(164, 44, "#25D0A6"); room.px(165, 44, "#25D0A6")
    room.px(167, 45, "#7885A3")
    for fy_c in (50, 59):
        room.rect(164, fy_c - 2, 4, 5, "#233044")
        room.rect(163, fy_c - 1, 6, 3, "#233044")
        room.rect(164, fy_c - 1, 4, 3, "#1A2233")
        room.px(165, fy_c, "#4B8B8C"); room.px(166, fy_c, "#4B8B8C")
    room.rect(170, 43, 2, 24, "#3B445C")
    room.rect(172, 44, 21, 21, "#495470")
    room.rect(173, 45, 19, 19, "#0D121E")
    room.rect(174, 46, 17, 13, "#141B2B")
    room.rect(174, 47, 3, 5, "#263147"); room.px(175, 49, "#529994")
    room.rect(179, 47, 6, 6, "#364159")
    room.rect(180, 48, 4, 4, "#1C2436")
    room.rect(181, 49, 2, 2, "#3FE0BA")
    room.rect(187, 47, 1, 6, "#93B4E0")
    room.rect(189, 47, 1, 6, "#79C08B")
    room.rect(174, 55, 16, 3, "#364059")
    room.rect(174, 55, 16, 1, "#526082")
    room.rect(176, 56, 9, 1, "#7EC4CF")
    room.rect(173, 59, 19, 5, "#22293B")
    room.rect(173, 59, 19, 1, "#3B455E")
    room.sprite(175, 60, ["..T..", ".TTT.", ".T.T.", "T...T"], {"T": "#25D0A6"})
    room.rect(182, 61, 8, 1, "#4B5878")
    room.px(174, 46, "#3C4C6B"); room.px(175, 47, "#3C4C6B")
    room.px(189, 62, "#34415C"); room.px(190, 61, "#34415C")

    # Retro Digital Pomodoro Timer on Top of PC Tower (Fast-Forwarded 20s Time-Lapse)
    room.rect(166, 34, 23, 8, "#2A3042")
    room.rect(167, 34, 21, 1, "#4E5978")
    room.rect(173, 33, 9, 1, "#E05A5A")
    room.rect(168, 35, 19, 6, "#090D15")
    room.rect(168, 41, 3, 1, "#181C26")
    room.rect(184, 41, 3, 1, "#181C26")

    pomo_digits = {
        "0": ["DDD", "D.D", "D.D", "D.D", "DDD"],
        "1": ["..D", "..D", "..D", "..D", "..D"],
        "2": ["DDD", "..D", "DDD", "D..", "DDD"],
        "3": ["DDD", "..D", "DDD", "..D", "DDD"],
        "4": ["D.D", "D.D", "DDD", "..D", "..D"],
        "5": ["DDD", "D..", "DDD", "..D", "DDD"],
        "6": ["DDD", "D..", "DDD", "D.D", "DDD"],
        "7": ["DDD", "..D", "..D", "..D", "..D"],
        "8": ["DDD", "D.D", "DDD", "D.D", "DDD"],
        "9": ["DDD", "D.D", "DDD", "..D", "DDD"],
    }

    def make_pomo_frame(text_str, color, colon_on=True, done_top_led=False):
        cv = PixelCanvas(COLS, ROWS)
        digits = [ch for ch in text_str if ch != ":"]
        for dx, ch in zip([169, 173, 179, 183], digits):
            cv.sprite(dx, 36, pomo_digits[ch], {"D": color})
        if colon_on:
            cv.px(177, 37, color)
            cv.px(177, 39, color)
        if done_top_led:
            cv.rect(173, 33, 9, 1, "#7CE0A0")
        return cv

    pomo_f1 = make_pomo_frame("25:00", "#F2C46D", colon_on=True)
    pomo_f2 = make_pomo_frame("19:40", "#F2C46D", colon_on=False)
    pomo_f3 = make_pomo_frame("13:25", "#F2C46D", colon_on=True)
    pomo_f4 = make_pomo_frame("06:10", "#F2C46D", colon_on=False)
    pomo_f5 = make_pomo_frame("00:00", "#7CE0A0", colon_on=True, done_top_led=True)

    pc_led = PixelCanvas(COLS, ROWS)
    pc_led.px(168, 44, "#E0AF68")
    pc_led.px(181, 49, "#9CF5E1")

    # Wide Main Monitor: 3-Pane Split Tmux AI-Agent Buffers
    room.rect(202, 35, 53, 28, "#32394C")
    room.rect(203, 35, 51, 1, "#505A75")
    room.rect(204, 37, 49, 24, "#0B1018")
    room.rect(225, 63, 7, 4, "#242938")
    room.rect(218, 66, 21, 2, "#384054")
    room.rect(228, 37, 1, 22, "#2E3B52")
    room.rect(204, 48, 24, 1, "#2E3B52")
    room.rect(204, 59, 49, 2, "#182230")
    room.rect(204, 59, 10, 2, "#4B8F6A")
    room.rect(216, 59, 8, 2, "#2B394F")
    room.rect(245, 59, 8, 2, "#2B394F")
    room.rect(206, 39, 3, 1, "#79C08B"); room.rect(210, 39, 10, 1, "#9FB1C9")
    room.rect(206, 50, 3, 1, "#79C08B"); room.rect(210, 50, 8, 1, "#899BB5")
    room.rect(230, 39, 3, 1, "#7EC4CF"); room.rect(234, 39, 12, 1, "#B8C7DB")
    for ly, lx, lw, lc in [
        (41, 206, 16, "#5C738F"), (43, 206, 13, "#79C08B"),
        (52, 206, 17, "#5B6E87"), (54, 206, 12, "#6C87A6"),
        (41, 231, 18, "#7A93B2"), (43, 231, 14, "#5C738F"),
        (45, 231, 17, "#91A9C4"), (47, 231, 12, "#79C08B"),
        (49, 231, 18, "#5C738F"), (51, 231, 15, "#7EC4CF"),
    ]:
        room.rect(lx, ly, lw, 1, lc)

    ag_f1 = PixelCanvas(COLS, ROWS)
    ag_f1.rect(206, 45, 9, 1, "#9CC7A8"); ag_f1.px(216, 45, "#EAE8E1")
    ag_f1.rect(206, 56, 8, 1, "#7EC4CF"); ag_f1.px(215, 56, "#EAE8E1")
    ag_f1.rect(231, 53, 10, 1, "#A8BED6"); ag_f1.px(242, 53, "#EAE8E1")

    ag_f2 = PixelCanvas(COLS, ROWS)
    ag_f2.rect(206, 45, 16, 1, "#9CC7A8"); ag_f2.px(223, 45, "#EAE8E1")
    ag_f2.rect(206, 56, 14, 1, "#7EC4CF"); ag_f2.px(221, 56, "#EAE8E1")
    ag_f2.rect(231, 53, 16, 1, "#A8BED6")
    ag_f2.rect(231, 55, 8, 1, "#79C08B"); ag_f2.px(240, 55, "#EAE8E1")

    ag_f3 = PixelCanvas(COLS, ROWS)
    ag_f3.rect(206, 45, 18, 1, "#79C08B")
    ag_f3.rect(206, 46, 7, 1, "#7EC4CF"); ag_f3.px(214, 46, "#EAE8E1")
    ag_f3.rect(206, 56, 17, 1, "#79C08B")
    ag_f3.rect(231, 53, 17, 1, "#7A93B2")
    ag_f3.rect(231, 55, 15, 1, "#9CC7A8"); ag_f3.px(247, 55, "#EAE8E1")

    # Mechanical Keyboard (keyboard-only dev, no mouse)
    room.rect(213, 66, 30, 2, "#353C4F")
    for kx in range(214, 242, 2):
        room.px(kx, 65, "#687494")
    room.px(214, 65, "#D97862")

    # Steaming Ceramic Coffee Mug
    desk_mug = PixelCanvas(COLS, ROWS)
    desk_mug.sprite(259, 60, [
        "..CCCCCC....", ".CBBBBBBC...", ".CBBBBBBCCC.", ".CBBBBBBC.CC",
        ".CBBBBBBC.CC", ".CBBBBBBCCC.", ".CBBBBBBC...", "..CCCCCC....",
    ], {"C": "#DED7C8", "B": "#9E785D"})

    # Compact Desktop Audio DAC
    room.rect(275, 63, 13, 5, "#262C3D")
    room.rect(275, 63, 13, 1, "#4C5773")
    room.rect(276, 65, 2, 1, "#F2B863")
    room.px(279, 65, "#5A6682")
    room.rect(283, 64, 3, 3, "#545E78")
    room.px(284, 65, "#9BA6C4")

    # Right Desk: Books, Pen Cup, 3-Tier Wooden Mini Drawer, Potted Plant
    room.rect(342, 63, 22, 5, "#495B7A")
    room.rect(342, 65, 22, 2, "#DBD5C7")
    room.rect(344, 59, 18, 4, "#854B4D")
    room.rect(344, 61, 18, 1, "#B86E70")
    room.rect(347, 56, 13, 3, "#587561")
    room.rect(347, 57, 13, 1, "#8CB096")

    room.rect(367, 57, 8, 11, "#3A4459")
    room.rect(367, 57, 8, 1, "#556380")
    room.rect(369, 51, 2, 6, "#E0AF68")
    room.rect(372, 53, 2, 4, "#7AA2F7")
    room.rect(373, 52, 1, 5, "#D96B78")

    room.rect(379, 51, 6, 2, "#EBD383")
    room.rect(379, 52, 6, 1, "#C9AB59")
    room.rect(388, 52, 3, 1, "#8EA5C9")
    room.rect(376, 53, 18, 1, "#78523E")
    room.rect(377, 53, 16, 1, "#9C7057")
    room.rect(377, 54, 16, 14, "#4F3529")
    room.rect(378, 54, 14, 13, "#36231B")
    for dy in (55, 59, 63):
        room.rect(379, dy, 12, 3, "#7A533F")
        room.rect(379, dy, 12, 1, "#9C7057")
        room.rect(379, dy + 2, 12, 1, "#5C3D2E")
        room.rect(384, dy + 1, 2, 1, "#E6BE73")
        room.rect(384, dy + 2, 2, 1, "#422B20")
    room.rect(377, 67, 16, 1, "#3A261D")
    room.rect(379, 67, 12, 1, "#5C3D2E")

    room.sprite(395, 53, [
        ".......GG..GG.......", ".....GGLGGGLGG......", "...GGLGGGGGLGGLG....",
        "..GLGGGGLGGGGGLGG...", "...GGGGGLGGGGGGG....", ".GGLGGGGGGGGGGGLGG..",
        "GLGGGGGLGGGGGLGGGLG.", "..GGGGGGGGGGGGGGG...", "....GGGGGGGGGGG.....",
        "...PPPPPPPPPPPPP....", "....PDDDDDDDDDP.....", "....PDDDDDDDDDP.....",
        "....PDDDDDDDDDP.....", ".....PDDDDDDDP......", "......PPPPPPP.......",
    ], {"G": "#2A5738", "L": "#5CA667", "P": "#B56448", "D": "#854531"})

    # Window Mullions, Curtains, and Recessed Cat Sill Mat
    mullions = PixelCanvas(COLS, ROWS)
    mullions.rect(WX + WW // 2 - 1, WY, 3, WH, "#2E2838")
    mullions.rect(WX + WW // 2, WY, 1, WH, "#433A52")
    mullions.rect(WX, WY + WH // 2, WW, 3, "#2E2838")
    mullions.rect(WX, WY + WH // 2 + 1, WW, 1, "#433A52")
    mullions.rect(WX, WY, 5, WH, "#252B3E")
    mullions.rect(WX + 5, WY, 1, WH, "#363E59")
    mullions.rect(WX + WW - 5, WY, 5, WH, "#252B3E")
    mullions.rect(WX + WW - 6, WY, 1, WH, "#363E59")
    mullions.rect(301, 49, 25, 2, "#8E5346")
    mullions.rect(302, 49, 23, 1, "#C98975")

    # Window Exterior: City Skyline, Stars, Clouds, Orbiting Sun and Crescent Moon
    skyline = PixelCanvas(COLS, ROWS)
    city_lights = PixelCanvas(COLS, ROWS)
    for x in range(WX, WX + WW):
        hy = int(43 - 3.0 * math.sin((x - WX) * 0.085))
        for y in range(hy, WY + WH):
            skyline.px(x, y, "#1C2336")
    for bx, by, bw, bh in [
        (301, 40, 8, 10), (310, 36, 9, 14), (320, 41, 7, 9),
        (328, 37, 10, 13), (339, 34, 9, 16), (349, 39, 8, 11), (358, 36, 10, 14),
    ]:
        skyline.rect(bx, by, bw, bh, "#151B2B" if (bx % 2 == 0) else "#1B2236")
        for wy_l in range(by + 2, WY + WH - 1, 3):
            for wx_l in range(bx + 2, bx + bw - 1, 3):
                if (wx_l * 7 + wy_l * 13) % 3 != 0:
                    city_lights.rect(wx_l, wy_l, 1, 2, "#F5CA6E")

    stars_a = PixelCanvas(COLS, ROWS)
    stars_b = PixelCanvas(COLS, ROWS)
    for sx, sy in [(305, 14), (317, 18), (327, 13), (343, 15), (356, 14), (364, 20), (313, 25), (349, 24)]:
        stars_a.px(sx, sy, "#EEF2FF")
    for sx, sy in [(311, 15), (323, 21), (338, 19), (352, 17), (361, 13), (345, 27)]:
        stars_b.px(sx, sy, "#B8C7E8")

    clouds = PixelCanvas(COLS, ROWS)
    clouds.sprite(304, 17, [
        "....CCCCCC.....", "..CCCCCCCCCC...", ".CCCCCCCCCCCCC.", "..SSSSSSSSSSS..",
    ], {"C": "#F2F5FA", "S": "#C2CEDE"})
    clouds.sprite(344, 21, ["..CCCCC..", ".CCCCCCC.", "..SSSSS.."], {"C": "#F2F5FA", "S": "#C2CEDE"})

    pivot_x, pivot_y, orbit_r = 668, 110, 66
    sun_cv = PixelCanvas(10, 10)
    sun_cv.sprite(0, 0, [
        "...OOOO...", ".OOYYYYOO.", ".OYYYYYYO.", "OYYYWWYYYO", "OYYWWWWYYO",
        "OYYWWWWYYO", "OYYYWWYYYO", ".OYYYYYYO.", ".OOYYYYOO.", "...OOOO...",
    ], {"O": "#F2B65A", "Y": "#FFE285", "W": "#FFF9DB"})
    sun_paths = sun_cv.to_svg_paths(S, ox=-10, oy=-10)

    moon_cv = PixelCanvas(10, 10)
    moon_cv.sprite(0, 0, [
        "....MMMM..", "..MMMMM...", ".MMMM.....", "MMMM......", "MMM.......",
        "MMM.......", "MMMM......", ".MMMM.....", "..MMMMM...", "....MMMM..",
    ], {"M": "#F2EFE0"})
    moon_paths = moon_cv.to_svg_paths(S, ox=-10, oy=-10)

    # Orange Tabby Cat Continuous Window-Nook Routine
    cat_pal = {
        "k": "#3D1E0D", "O": "#E88B3E", "o": "#F7AC5E", "S": "#C26022",
        "C": "#FCE3C5", "p": "#E89296", "E": "#1E1612",
        "R": "#D95763", "r": "#A63744", "L": "#F28B94",
        "Z": "#D8E4FA", "z": "#95AACF",
    }

    cat_stretch = PixelCanvas(COLS, ROWS)
    cat_stretch.sprite(303, 39, [
        "..kk................", ".kOk................", ".kSk..kkk...........",
        "..kOkkOSOk..k..k....", "...kOOOOOOkOkkOk....", "...kOOSOOOOOpOOk....",
        "...kOk.kOOOOEEOk....", "...kOk..kOOCpCCk....", "...kCk...kCCCCk.....",
        "...kCk....kkkk......",
    ], cat_pal)

    cat_hop_down = PixelCanvas(COLS, ROWS)
    cat_hop_down.sprite(304, 51, [
        "..kk.............", ".kOk.............", ".kSk..kkkk.......",
        "..kOkkOSOk.k..k..", "...kOOOOOOkOkkOk.", "...kOOSOOOOOpOOk.",
        "...kOkkOOOOOEOOk.", "...kCk..kOOCpCCk.", "....k....kCCCCk..",
        "..........kkkk...",
    ], cat_pal)

    yarn_idle = PixelCanvas(COLS, ROWS)
    yarn_idle.sprite(328, 63, [".kRRk.", "kRLRRk", "kRrrRk", "kRRrRk", ".kkkk."], cat_pal)
    yarn_idle.px(326, 67, "#D95763"); yarn_idle.px(327, 67, "#A63744")

    cat_play_a = PixelCanvas(COLS, ROWS)
    cat_play_a.sprite(294, 57, [
        ".kk.......................", "kOk..........k..k.........", "kSk.........kOkkOk........",
        ".kOk..kkkk..kOpOOk........", "..kOkkOOSOk.kOOOOOk.......", "...kOOOOOOOkOEOOEOk.......",
        "...kOOSOOOOOOOCpCOk.......", "...kOOOOOOOOOOOOCCk..kRRk.", "...kOk.kOOOOkk.kCCk.kRLRRk",
        "...kCk..kOk.....kk..kRrrRk", "...kCk..kCk.........kRRrRk",
    ], cat_pal)

    cat_play_b = PixelCanvas(COLS, ROWS)
    cat_play_b.sprite(295, 57, [
        "..kk...........................", "..kOk........k..k..............",
        ".kSk........kOkkOk.............", ".kOk..kkkk..kOpOOk.............",
        "..kOkkOOSOk.kOOOOOk............", "...kOOOOOOOkOEOOEOk............",
        "...kOOSOOOOOOOCpCOk............", "...kOOOOOOOOOOOOOOk.......kRRk.",
        "...kOk.kOOOOkkkkCCk..r...kRLRRk", "...kCk..kOk.....kCCk....kRrrRk.",
        "...kCk..kCk......kk......kRRrRk",
    ], cat_pal)

    cat_hop_up = PixelCanvas(COLS, ROWS)
    cat_hop_up.sprite(304, 47, [
        "........k..k.......", ".......kOkkOk......", "......kOpOOOk......",
        ".....kOOEOOOk......", "....kOOCpCCOk......", "...kOOOOOOkCk......",
        "..kOOSOOOOk........", ".kOOOOOOk..........", ".kOk.kOOk..........",
        "kSk...kCk..........", "kOk................",
    ], cat_pal)

    cat_win_a = PixelCanvas(COLS, ROWS)
    cat_win_a.sprite(306, 37, [
        "..k..k..k..k....", "..kOkOkkOkOk....", "..kOOOOOOOOk....", "..kOOSOOOSOk....",
        "...kOOOOOOk.....", "..kOOSOOOSOk....", ".kOOOOOOOOOOk...", ".kOOSOOOOOSOk.kk",
        ".kOOOOOOOOOOkkOk", ".kOOSOOOOOSOkSk.", ".kOOOOOOOOOOkOk.", "..kOOOOOOOOkkOk.",
        "..kkkkkkkkkkkk..",
    ], cat_pal)

    cat_win_b = PixelCanvas(COLS, ROWS)
    cat_win_b.sprite(306, 37, [
        "..k..k..k..k.....", "..kOkOkkOkOk.....", "..kOOOOOOOOk.....", "..kOOSOOOSOk.....",
        "...kOOOOOOk......", "..kOOSOOOSOk.....", ".kOOOOOOOOOOk....", ".kOOSOOOOOSOk..kk",
        ".kOOOOOOOOOOk.kOk", ".kOOSOOOOOSOk.kSk", ".kOOOOOOOOOOkkOk.", "..kOOOOOOOOkkOk..",
        "..kkkkkkkkkkkk...",
    ], cat_pal)

    cat_sleep_1 = PixelCanvas(COLS, ROWS)
    cat_sleep_1.sprite(304, 42, [
        "....k..k...........", "...kOkkOk..kkkk....", "..kOpOOOkOkOOSOk...",
        ".kOOOOOOOSOOOOOOk..", ".kOkkOkkOOOOOSOOOk.", ".kOOCpCOOOOOOOOOOk.",
        "..kCCCCkOOOOOOkkOk.", "...kkkkkkkkkkkkkk..",
    ], cat_pal)

    cat_sleep_2 = PixelCanvas(COLS, ROWS)
    cat_sleep_2.sprite(304, 41, [
        "...........kkkk....", "....k..k..kOOSOk...", "...kOkkOkkOOOOOOk..",
        "..kOpOOOkOSOOOOOOk.", ".kOOOOOOOSOOOOOOOk.", ".kOkkOkkOOOOOSOOOk.",
        ".kOOCpCOOOOOOOOOOk.", "..kCCCCkOOOOOOkkOk.", "...kkkkkkkkkkkkkk..",
    ], cat_pal)

    zzz_1 = PixelCanvas(COLS, ROWS)
    zzz_1.sprite(319, 37, ["zzz", "..z", ".z.", "zzz"], cat_pal)
    zzz_2 = PixelCanvas(COLS, ROWS)
    zzz_2.sprite(319, 37, ["zzz", "..z", ".z.", "zzz"], cat_pal)
    zzz_2.sprite(323, 32, ["ZZZ", "..Z", ".Z.", "ZZZ"], cat_pal)
    zzz_3 = PixelCanvas(COLS, ROWS)
    zzz_3.sprite(323, 32, ["ZZZ", "..Z", ".Z.", "ZZZ"], cat_pal)
    zzz_3.sprite(327, 27, ["ZZZ", "..Z", ".Z.", "ZZZ"], cat_pal)

    # True-Scale Grounded Back-View Dev, Modern Rear Ergonomic Chair, and 2-Beat Realistic Coffee Sip
    dev_pal = {
        "k": "#0D1018", "H": "#36272B", "h": "#523B3F", "r": "#6E5252", "d": "#21171C",
        "S": "#E6B99C", "s": "#C28D70", "Q": "#EAE3D7", "W": "#D4CBBF", "u": "#AEA599",
        "v": "#857D73", "e": "#5D5750", "G": "#46736A", "D": "#2D4F48", "b": "#4A5673",
        "c": "#313A50", "C": "#1D2333", "M": "#151926", "K": "#10141F", "J": "#454D63",
        "j": "#2F3547", "t": "#1E2230", "Z": "#9E9488", "z": "#696159", "P": "#E0D9CA",
        "B": "#9E785D", "w": "#C7C3B8",
    }

    dev_back_code1 = [
        "..............kHHHHHHk..............",
        "............kHhhHHHHHHHk............",
        "...........krhhHHHHHHHHHk...........",
        "..........krHHHHHHHHHHHHrk..........",
        "..........krHHHHHHHHHHHHrk..........",
        "..........kHHHHHHHHHHHHHHk..........",
        "..........kSHHHHHHHHHHHHSk..........",
        "..........ksHHHHHHHHHHHHsk..........",
        "...........kHHHHHHHHHHHHk...........",
        "...........kdHHHHHHHHHHdk...........",
        "............kdddHHHHdddk............",
        "...........kkvvvvvvvvvvkk...........",
        ".........kkQWvvveeeevvvWQkk.........",
        ".......kkQQWWuvvveeeevvuWWQQkk......",
        "......kQQWWWWuuvvvvvvvuuWWWWQk......",
        ".....kQQWWWWuWWWWWWWWWWuWWWWuQk.....",
        "....kQQWWWWWuvvQQQQQQvvuWWWWWuk.....",
        "....kQWWWWuWWuuGGGGGGuuWWuWWWWuk....",
        "...kQWWWWuWWuuWbbbbbbWuuWWuWWWWuk...",
        "...kQWWWWuWWubCCCCCCCCbuWWuWWWWuk...",
        "..kQWWWWuWWubCCMMMMMMCCbuWWuWWWWuk..",
        "..kQWWWWuWWbcCMcMMMMcMCcbWWuWWWWuk..",
        "..kQWWWWuWbcCMMcCMMCcMMCcbWuWWWWuk..",
        "..kQWWWuuWbcCMMMbccbMMMCcbWuuWWWuk..",
        "..kQWWWuuubcCMMMbccbMMMCcbuuuWWWuk..",
        "..kWWuuuuvbcCMMMbccbMMMCcbvuuuuWWk..",
        "...kGGDDDkbcCMMMbccbMMMCcbkDDDGGk...",
        "...kDDkk..bcCMMMbccbMMMCcb..kkDDk...",
        "....kk.kbbbcCMMMbccbMMMCcbbbkk.kk...",
        "......kCCCbcCMMMbccbMMMCcbCCCk......",
        "......kCCkbcCbbbbbbbbbbCcbkCCk......",
        ".......kCkbcCccccccccccCcbkCk.......",
        ".......kCkbcCMMMbccbMMMCcbkCk.......",
        ".......kCkbcCMMMbccbMMMCcbkCk.......",
        ".......kCkbcCMMMbccbMMMCcbkCk.......",
        ".......kCkbcCMMMbccbMMMCcbkCk.......",
        ".......kCkbCCMMMbccbMMMCCbkCk.......",
        ".......kCk.bCCCCCCCCCCCCb.kCk.......",
        ".......kCkJbCCCCCCCCCCCCbJkCk.......",
        ".......kCJjbbbbbbbbbbbbbbjJCk.......",
        ".......kCCJCCCCCCCCCCCCCCJCCk.......",
        "........kCCCCCCCCCCCCCCCCCCk........",
        ".........kKKKKKKKKKKKKKKKKk.........",
        ".........kJjtKKKKKKKKKKtjJk.........",
        ".........kJJjKKKbbbbKKKjJJk.........",
        ".........kJJjtKKbccbKKtjJJk.........",
        ".........kJJj..kcbCKk..jJJk.........",
        ".........kJJj..kcbCKk..jJJk.........",
        ".........kJjt..kcbCKk..tjJk.........",
        ".........kjjt..kcbCKk..tjjk.........",
        ".........kZzk..kcbCKk..kzZk.........",
        "........kZZzk.kKcbCKKk.kzZZk........",
        "........kzzzkCcbCCbcCk.kzzzk........",
        "........kkCCKcbCCbcKCCkk.kk.........",
        "........kkCCKKk.kKKk.kKKCCkk........",
        ".......kKKKk.....kk.....kKKKk.......",
    ]

    dev_lower_static = dev_back_code1[28:]
    dev_upper_code1 = dev_back_code1[:28]

    dev_upper_code2 = list(dev_upper_code1)
    dev_upper_code2[23] = ".kQWWWWuuWbcCMMMbccbMMMCcbWuuWWWuk.."
    dev_upper_code2[24] = ".kQWWWWuuvbcCMMMbccbMMMCcbvuuWWWWuk."
    dev_upper_code2[25] = "..kWWuuuuvbcCMMMbccbMMMCcbvuuuWWuk.."
    dev_upper_code2[26] = "...kGDDDk.bcCMMMbccbMMMCcbkDDGGDk..."
    dev_upper_code2[27] = "....kDkk..bcCMMMbccbMMMCcb..kkDDk..."

    dev_sip_lift = list(dev_upper_code1)
    dev_sip_lift[0]  = "...............kHHHHHHk............."
    dev_sip_lift[1]  = ".............kHHHHHHhhHk............"
    dev_sip_lift[2]  = "............kHHHHHHHHhhHk..........."
    dev_sip_lift[3]  = "...........kHHHHHHHHHHHHrk.........."
    dev_sip_lift[4]  = "...........kHHHHHHHHHHHHSk.........."
    dev_sip_lift[5]  = "...........kHHHHHHHHHHHHSSk..w......"
    dev_sip_lift[6]  = "...........kHHHHHHHHHHHHSk..w.w....."
    dev_sip_lift[7]  = "...........kHHHHHHHHHHHSk..kPPPPk..."
    dev_sip_lift[8]  = "............kHHHHHHHHHHsk.kPBBBBPk.."
    dev_sip_lift[9]  = "............kddHHHHHHHssk.kPBBBBPkk."
    dev_sip_lift[10] = ".............kdddHHHHddk..kSPBBPPPk."
    dev_sip_lift[11] = "...........kkvvvvvvvvvvkk.ksSPPPPk.."
    dev_sip_lift[12] = ".........kkQWvvveeeevvvWQk.kGDkkk..."
    dev_sip_lift[13] = ".......kkQQWWuvvveeeevvuWWQkWWuk...."
    dev_sip_lift[14] = "......kQQWWWWuuvvvvvvvuuWWWWWWuk...."
    dev_sip_lift[15] = ".....kQQWWWWuWWWWWWWWWWuWWWWWWuk...."
    dev_sip_lift[16] = "....kQQWWWWWuvvQQQQQQvvuWWWWWuk....."
    dev_sip_lift[17] = "....kQWWWWuWWuuGGGGGGuuWWuWWWuk....."
    dev_sip_lift[18] = "...kQWWWWuWWuuWbbbbbbWuuWWuWuk......"
    dev_sip_lift[19] = "...kQWWWWuWWubCCCCCCCCbuWWuuk......."
    dev_sip_lift[20] = "..kQWWWWuWWubCCMMMMMMCCbuWk........."
    dev_sip_lift[21] = "..kQWWWWuWWbcCMcMMMMcMCcbk.........."
    dev_sip_lift[22] = "..kQWWWWuWbcCMMcCMMCcMMCcb.........."
    dev_sip_lift[23] = "..kQWWWuuWbcCMMMbccbMMMCcb.........."
    dev_sip_lift[24] = "..kQWWWuuubcCMMMbccbMMMCcb.........."
    dev_sip_lift[25] = "..kWWuuuuvbcCMMMbccbMMMCcb.........."
    dev_sip_lift[26] = "...kGGDDDkbcCMMMbccbMMMCcb.........."
    dev_sip_lift[27] = "...kDDkk..bcCMMMbccbMMMCcb.........."

    dev_sip_drink = list(dev_upper_code1)
    dev_sip_drink[0]  = ".............kHHHHHHk..............."
    dev_sip_drink[1]  = "...........kHhhHHHHHHHk.....w......."
    dev_sip_drink[2]  = "..........krhhHHHHHHHHHk...w..w....."
    dev_sip_drink[3]  = "..........krHHHHHHHHHHHHk...kPPPk..."
    dev_sip_drink[4]  = "..........kHHHHHHHHHHHHSk..kPBBPPk.."
    dev_sip_drink[5]  = "..........kHHHHHHHHHHHHSSkPPBBBBPk.."
    dev_sip_drink[6]  = "..........kHHHHHHHHHHHHSSPBBBBPPPk.."
    dev_sip_drink[7]  = "...........kHHHHHHHHHHHssPPBBPPkPk.."
    dev_sip_drink[8]  = "...........kddHHHHHHHHssk.kSSPPkk..."
    dev_sip_drink[9]  = "............kdddHHHHHddk...ksSPPk..."
    dev_sip_drink[10] = "...........kkvvvvvvvvvvkk...kGGDDk.."
    dev_sip_drink[11] = ".........kkQWvvveeeevvvWQk..kWQQWuk."
    dev_sip_drink[12] = ".......kkQQWWuvvveeeevvuWWQkQWWWWuk."
    dev_sip_drink[13] = "......kQQWWWWuuvvvvvvvuuWWWWWWWWWuk."
    dev_sip_drink[14] = ".....kQQWWWWuWWWWWWWWWWuWWWWWWWWuk.."
    dev_sip_drink[15] = "....kQQWWWWWuvvQQQQQQvvuWWWWWWWuk..."
    dev_sip_drink[16] = "....kQWWWWuWWuuGGGGGGuuWWuWWWWuk...."
    dev_sip_drink[17] = "...kQWWWWuWWuuWbbbbbbWuuWWuWWuk....."
    dev_sip_drink[18] = "...kQWWWWuWWubCCCCCCCCbuWWuuk......."
    dev_sip_drink[19] = "..kQWWWWuWWubCCMMMMMMCCbuWuk........"
    dev_sip_drink[20] = "..kQWWWWuWWubCCMMMMMMCCbuWk........."
    dev_sip_drink[21] = "..kQWWWWuWWbcCMcMMMMcMCcbk.........."
    dev_sip_drink[22] = "..kQWWWWuWbcCMMcCMMCcMMCcb.........."
    dev_sip_drink[23] = "..kQWWWuuWbcCMMMbccbMMMCcb.........."
    dev_sip_drink[24] = "..kQWWWuuubcCMMMbccbMMMCcb.........."
    dev_sip_drink[25] = "..kWWuuuuvbcCMMMbccbMMMCcb.........."
    dev_sip_drink[26] = "...kGGDDDkbcCMMMbccbMMMCcb.........."
    dev_sip_drink[27] = "...kDDkk..bcCMMMbccbMMMCcb.........."

    dev_back_glance = list(dev_upper_code1)
    dev_back_glance[0]  = "...............kHHHHHHk............."
    dev_back_glance[1]  = ".............kHHHHHHhhHk............"
    dev_back_glance[2]  = "............kHHHHHHHHhhHk..........."
    dev_back_glance[3]  = "...........kHHHHHHHHHHHHrk.........."
    dev_back_glance[4]  = "...........kHHHHHHHHHHHHrk.........."
    dev_back_glance[5]  = "...........kHHHHHHHHHHHHHSk........."
    dev_back_glance[6]  = "...........kHHHHHHHHHHHHHSSk........"
    dev_back_glance[7]  = "...........kHHHHHHHHHHHHHSk........."
    dev_back_glance[8]  = "............kHHHHHHHHHHHsk.........."
    dev_back_glance[9]  = "............kddHHHHHHHHssk.........."
    dev_back_glance[10] = ".............kdddHHHHdddk..........."

    cv_dev_lower    = PixelCanvas(COLS, ROWS); cv_dev_lower.sprite(210, 66, dev_lower_static, dev_pal)
    cv_dev_code1    = PixelCanvas(COLS, ROWS); cv_dev_code1.sprite(210, 38, dev_upper_code1, dev_pal)
    cv_dev_code2    = PixelCanvas(COLS, ROWS); cv_dev_code2.sprite(210, 38, dev_upper_code2, dev_pal)
    cv_dev_sip_lift = PixelCanvas(COLS, ROWS); cv_dev_sip_lift.sprite(210, 38, dev_sip_lift, dev_pal)
    cv_dev_sip_drk  = PixelCanvas(COLS, ROWS); cv_dev_sip_drk.sprite(210, 38, dev_sip_drink, dev_pal)
    cv_dev_glance   = PixelCanvas(COLS, ROWS); cv_dev_glance.sprite(210, 38, dev_back_glance, dev_pal)

    st1 = PixelCanvas(COLS, ROWS)
    st1.px(262, 58, "#C7C3B8"); st1.px(263, 56, "#9A968C"); st1.px(265, 57, "#A6A298")
    st2 = PixelCanvas(COLS, ROWS)
    st2.px(263, 58, "#C7C3B8"); st2.px(262, 55, "#9A968C"); st2.px(264, 56, "#A6A298"); st2.px(266, 54, "#75726B")
    st3 = PixelCanvas(COLS, ROWS)
    st3.px(262, 57, "#C7C3B8"); st3.px(264, 54, "#9A968C"); st3.px(265, 56, "#A6A298")

    heart_cv = PixelCanvas(COLS, ROWS)
    heart_cv.sprite(236, 2, [
        ".HH.HH.", "HhhHHhH", "HHHHHHH", ".HHHHH.", "..HHH..", "...H...",
    ], {"H": "#EB6E7D", "h": "#FFA8B5"})

    anim_css = """
    /* Clean Frame-0 / Static-Renderer Base States (prevents stacked sprites before/without CSS animation) */
    .sky-noon, .sky-sunset, .sky-night, .beam-noon, .beam-sunset,
    .stars-a, .stars-b, .city-lights, .night-room,
    .pm-2, .pm-3, .pm-4, .pm-5, .ag-2, .ag-3,
    .cat-hdn, .cat-pl-a, .cat-pl-b, .cat-hup, .cat-win-a, .cat-win-b,
    .cat-slp-1, .cat-slp-2, .cat-zzz-wrap, .zz-2, .zz-3,
    .dev-f2, .dev-lift, .dev-drink, .dev-gl, .st-2, .st-3 { opacity: 0; }

    /* 20s Continuous Rotating-Clock Celestial Orbit */
    #celestial-wheel {
      transform-origin: 0px 0px;
      animation: clock-orbit 20s linear infinite;
    }
    @keyframes clock-orbit {
      0%   { transform: rotate(-76deg); }
      25%  { transform: rotate(-4deg); }
      50%  { transform: rotate(62deg); }
      75%  { transform: rotate(196deg); }
      100% { transform: rotate(284deg); }
    }
    #moon-upright {
      transform-origin: 0px 0px;
      animation: moon-counter 20s linear infinite;
    }
    @keyframes moon-counter {
      0%   { transform: rotate(76deg); }
      25%  { transform: rotate(4deg); }
      50%  { transform: rotate(-62deg); }
      75%  { transform: rotate(-196deg); }
      100% { transform: rotate(-284deg); }
    }

    /* Synced 20s Sky Palettes and Sun-Position-Accurate Window Light Beams */
    .sky-morning, .beam-morning { animation: sk-morn 20s linear infinite; }
    .sky-noon,    .beam-noon    { animation: sk-noon 20s linear infinite; }
    .sky-sunset,  .beam-sunset  { animation: sk-suns 20s linear infinite; }
    .sky-night                  { animation: sk-nigh 20s linear infinite; }
    @keyframes sk-morn { 0%, 10% { opacity: 1; } 22%, 88% { opacity: 0; } 96%, 100% { opacity: 1; } }
    @keyframes sk-noon { 0%, 12% { opacity: 0; } 22%, 38% { opacity: 1; } 48%, 100% { opacity: 0; } }
    @keyframes sk-suns { 0%, 38% { opacity: 0; } 48%, 58% { opacity: 1; } 68%, 100% { opacity: 0; } }
    @keyframes sk-nigh { 0%, 56% { opacity: 0; } 66%, 88% { opacity: 1; } 96%, 100% { opacity: 0; } }

    .win-clouds { animation: drift-c 18s linear infinite, cf-day 20s linear infinite; }
    @keyframes drift-c { 0% { transform: translateX(-44px); } 100% { transform: translateX(88px); } }
    @keyframes cf-day  { 0%, 52% { opacity: 0.78; } 64%, 88% { opacity: 0.22; } 100% { opacity: 0.78; } }

    .stars-a { animation: sk-nigh 20s linear infinite; }
    .stars-b { animation: sk-nigh 20s linear infinite; }
    .twk-a   { animation: twk-op 2.4s steps(2) infinite; }
    .twk-b   { animation: twk-op 2.4s steps(2) 1.2s infinite; }
    @keyframes twk-op { 0%, 100% { opacity: 1; } 50% { opacity: 0.42; } }
    .city-lights { animation: city-on 20s linear infinite; }
    @keyframes city-on { 0%, 46% { opacity: 0; } 56%, 88% { opacity: 1; } 96%, 100% { opacity: 0; } }

    .night-room { animation: nr-glow 20s linear infinite; }
    @keyframes nr-glow { 0%, 48% { opacity: 0; } 58% { opacity: 0.45; } 68%, 88% { opacity: 1; } 96%, 100% { opacity: 0; } }

    /* Fast-Forwarded 20s Time-Lapse Pomodoro (25:00 -> 19:40 -> 13:25 -> 06:10 -> 00:00 -> 25:00) */
    .pm-1 { animation: pmf1 20s steps(1) infinite; }
    .pm-2 { animation: pmf2 20s steps(1) infinite; }
    .pm-3 { animation: pmf3 20s steps(1) infinite; }
    .pm-4 { animation: pmf4 20s steps(1) infinite; }
    .pm-5 { animation: pmf5 20s steps(1) infinite; }
    @keyframes pmf1 { 0%, 17%, 85%, 99% { opacity: 1; } 18%, 84%, 100% { opacity: 0; } }
    @keyframes pmf2 { 0%, 17%, 36%, 100% { opacity: 0; } 18%, 35% { opacity: 1; } }
    @keyframes pmf3 { 0%, 35%, 54%, 100% { opacity: 0; } 36%, 53% { opacity: 1; } }
    @keyframes pmf4 { 0%, 53%, 71%, 100% { opacity: 0; } 54%, 70% { opacity: 1; } }
    @keyframes pmf5 { 0%, 70%, 85%, 100% { opacity: 0; } 71%, 84% { opacity: 1; } }

    .pc-led { animation: pled 1.4s steps(1) infinite; }
    @keyframes pled { 0%, 45% { opacity: 1; } 46%, 100% { opacity: 0.2; } }

    /* 3-Pane Tmux AI Agents Streaming */
    .ag-1 { animation: agf1 1.8s steps(1) infinite; }
    .ag-2 { animation: agf2 1.8s steps(1) infinite; }
    .ag-3 { animation: agf3 1.8s steps(1) infinite; }
    @keyframes agf1 { 0%, 32% { opacity: 1; } 33%, 100% { opacity: 0; } }
    @keyframes agf2 { 0%, 32% { opacity: 0; } 33%, 65% { opacity: 1; } 66%, 100% { opacity: 0; } }
    @keyframes agf3 { 0%, 65% { opacity: 0; } 66%, 99% { opacity: 1; } 100% { opacity: 0; } }

    /* Orange Cat 20s Continuous Window-Nook Routine */
    .cat-str    { animation: c-str 20s steps(1) infinite; }
    .cat-hdn    { animation: c-hdn 20s steps(1) infinite; }
    .cat-pl-a   { animation: c-pla 20s steps(1) infinite; }
    .cat-pl-b   { animation: c-plb 20s steps(1) infinite; }
    .cat-hup    { animation: c-hup 20s steps(1) infinite; }
    .yarn-idle  { animation: y-idl 20s steps(1) infinite; }
    .cat-win-a  { animation: c-wna 20s steps(1) infinite; }
    .cat-win-b  { animation: c-wnb 20s steps(1) infinite; }
    .cat-slp-1  { animation: c-sl1 20s steps(1) infinite; }
    .cat-slp-2  { animation: c-sl2 20s steps(1) infinite; }
    .cat-zzz-wrap { animation: c-zzz 20s steps(1) infinite; }

    @keyframes c-str { 0%, 15%, 96%, 99% { opacity: 1; } 16%, 95%, 100% { opacity: 0; } }
    @keyframes c-hdn { 0%, 15%, 20%, 100% { opacity: 0; } 16%, 19% { opacity: 1; } }
    @keyframes c-pla {
      0%, 19%, 25%, 31%, 37%, 43%, 48%, 100% { opacity: 0; }
      20%, 24%, 31%, 34%, 38%, 42% { opacity: 1; }
    }
    @keyframes c-plb {
      0%, 24%, 31%, 34%, 38%, 42%, 48%, 100% { opacity: 0; }
      25%, 30%, 35%, 37%, 43%, 47% { opacity: 1; }
    }
    @keyframes c-hup { 0%, 47%, 52%, 100% { opacity: 0; } 48%, 51% { opacity: 1; } }
    @keyframes y-idl { 0%, 19%, 48%, 99% { opacity: 1; } 20%, 47%, 100% { opacity: 0; } }
    @keyframes c-wna { 0%, 51%, 58%, 64%, 100% { opacity: 0; } 52%, 57% { opacity: 1; } }
    @keyframes c-wnb { 0%, 57%, 64%, 100% { opacity: 0; } 58%, 63% { opacity: 1; } }
    @keyframes c-sl1 {
      0%, 63%, 72%, 80%, 88%, 96%, 100% { opacity: 0; }
      64%, 71%, 80%, 87% { opacity: 1; }
    }
    @keyframes c-sl2 {
      0%, 71%, 80%, 87%, 96%, 100% { opacity: 0; }
      72%, 79%, 88%, 95% { opacity: 1; }
    }
    @keyframes c-zzz { 0%, 63%, 96%, 100% { opacity: 0; } 64%, 95% { opacity: 1; } }

    .zz-1 { animation: z1 2.1s steps(1) infinite; }
    .zz-2 { animation: z2 2.1s steps(1) infinite; }
    .zz-3 { animation: z3 2.1s steps(1) infinite; }
    @keyframes z1 { 0%, 32% { opacity: 0.9; } 33%, 100% { opacity: 0; } }
    @keyframes z2 { 0%, 32% { opacity: 0; } 33%, 65% { opacity: 0.9; } 66%, 100% { opacity: 0; } }
    @keyframes z3 { 0%, 65% { opacity: 0; } 66%, 99% { opacity: 0.9; } 100% { opacity: 0; } }

    /* 12s Back-View Dev Routine: Typing -> Lift Mug -> Tilt Back and Drink -> Lower Mug -> Window Glance */
    .dev-f1    { animation: df1 12s steps(1) infinite; }
    .dev-f2    { animation: df2 12s steps(1) infinite; }
    .dev-lift  { animation: dfl 12s steps(1) infinite; }
    .dev-drink { animation: dfd 12s steps(1) infinite; }
    .dev-gl    { animation: dfg 12s steps(1) infinite; }
    .desk-mug-wrap { animation: mug-desk 12s steps(1) infinite; }
    @keyframes df1 {
      0%, 6%, 14%, 20%, 28%, 34%, 42%, 48%, 92%, 99% { opacity: 1; }
      7%, 13%, 21%, 27%, 35%, 41%, 49%, 91%, 100%    { opacity: 0; }
    }
    @keyframes df2 {
      0%, 6%, 14%, 20%, 28%, 34%, 42%, 52%, 100% { opacity: 0; }
      7%, 13%, 21%, 27%, 35%, 41%, 49%, 51%      { opacity: 1; }
    }
    @keyframes dfl {
      0%, 51%, 57%, 70%, 75%, 100% { opacity: 0; }
      52%, 56%, 71%, 74%           { opacity: 1; }
    }
    @keyframes dfd { 0%, 56% { opacity: 0; } 57%, 70% { opacity: 1; } 71%, 100% { opacity: 0; } }
    @keyframes dfg { 0%, 74% { opacity: 0; } 75%, 91% { opacity: 1; } 92%, 100% { opacity: 0; } }
    @keyframes mug-desk { 0%, 51% { opacity: 1; } 52%, 74% { opacity: 0; } 75%, 100% { opacity: 1; } }

    .st-1 { animation: st1 1.8s steps(1) infinite; }
    .st-2 { animation: st2 1.8s steps(1) infinite; }
    .st-3 { animation: st3 1.8s steps(1) infinite; }
    @keyframes st1 { 0%, 32% { opacity: 0.85; } 33%, 100% { opacity: 0; } }
    @keyframes st2 { 0%, 32% { opacity: 0; } 33%, 65% { opacity: 0.85; } 66%, 100% { opacity: 0; } }
    @keyframes st3 { 0%, 65% { opacity: 0; } 66%, 99% { opacity: 0.85; } 100% { opacity: 0; } }

    .plush-heart { animation: bob-h 2.6s steps(2) infinite; }
    @keyframes bob-h { 0%, 100% { transform: translateY(0px); } 50% { transform: translateY(-2px); } }

    @media (prefers-reduced-motion: reduce) {
      * { animation: none !important; }
      .sky-morning, .sky-noon, .sky-sunset, .beam-morning, .beam-noon, .beam-sunset,
      .dev-f2, .dev-lift, .dev-drink, .dev-gl, .ag-2, .ag-3, .pm-2, .pm-3, .pm-4, .pm-5, .st-2, .st-3,
      .cat-str, .cat-hdn, .cat-pl-a, .cat-pl-b, .cat-hup, .cat-win-a, .cat-win-b, .cat-slp-2, .zz-1, .zz-3 { opacity: 0 !important; }
      .sky-night, .stars-a, .city-lights, .night-room, .dev-f1, .desk-mug-wrap, .ag-1, .pm-1, .st-1,
      .yarn-idle, .cat-slp-1, .cat-zzz-wrap, .zz-2 { opacity: 1 !important; }
      #celestial-wheel { transform: rotate(196deg) !important; }
      #moon-upright { transform: rotate(-196deg) !important; }
    }"""

    wx_px, wy_px, ww_px, wh_px = WX * S, WY * S, WW * S, WH * S
    banner_svg = f"""
  <g id="banner-scene" clip-path="url(#banner-clip)">
    <rect x="0" y="0" width="840" height="188" fill="#0D0E10"/>

    <g clip-path="url(#win-clip)">
      <g class="sky-morning">
        {build_sky_bands_svg(wx_px, wy_px, ww_px, wh_px, ["#4A72A0", "#7AA6C9", "#C5C8BD", "#ECBE91"])}
      </g>
      <g class="sky-noon">
        {build_sky_bands_svg(wx_px, wy_px, ww_px, wh_px, ["#2C69B3", "#5297D4", "#8AC2E8", "#C8E6F5"])}
      </g>
      <g class="sky-sunset">
        {build_sky_bands_svg(wx_px, wy_px, ww_px, wh_px, ["#262147", "#6E3A5C", "#CC6852", "#F2AE68"])}
      </g>
      <g class="sky-night">
        {build_sky_bands_svg(wx_px, wy_px, ww_px, wh_px, ["#090E20", "#111B36", "#1A294C", "#243761"])}
      </g>

      <g class="stars-a"><g class="twk-a">{stars_a.to_svg_paths(S)}</g></g>
      <g class="stars-b"><g class="twk-b">{stars_b.to_svg_paths(S)}</g></g>

      <g transform="translate({pivot_x}, {pivot_y})">
        <g id="celestial-wheel">
          <g transform="translate(0, {-orbit_r})">{sun_paths}</g>
          <g transform="translate(0, {orbit_r})">
            <g id="moon-upright">{moon_paths}</g>
          </g>
        </g>
      </g>

      <g class="win-clouds">{clouds.to_svg_paths(S)}</g>
      <g id="skyline">{skyline.to_svg_paths(S)}</g>
      <g class="city-lights">{city_lights.to_svg_paths(S)}</g>
    </g>

    <g id="room-interior">{room.to_svg_paths(S)}</g>
    <g id="win-mullions">{mullions.to_svg_paths(S)}</g>
    <g class="pc-led">{pc_led.to_svg_paths(S)}</g>

    <g class="pm-1">{pomo_f1.to_svg_paths(S)}</g>
    <g class="pm-2">{pomo_f2.to_svg_paths(S)}</g>
    <g class="pm-3">{pomo_f3.to_svg_paths(S)}</g>
    <g class="pm-4">{pomo_f4.to_svg_paths(S)}</g>
    <g class="pm-5">{pomo_f5.to_svg_paths(S)}</g>

    <g class="ag-1">{ag_f1.to_svg_paths(S)}</g>
    <g class="ag-2">{ag_f2.to_svg_paths(S)}</g>
    <g class="ag-3">{ag_f3.to_svg_paths(S)}</g>

    <g class="yarn-idle">{yarn_idle.to_svg_paths(S)}</g>

    <g class="cat-str">{cat_stretch.to_svg_paths(S)}</g>
    <g class="cat-hdn">{cat_hop_down.to_svg_paths(S)}</g>
    <g class="cat-pl-a">{cat_play_a.to_svg_paths(S)}</g>
    <g class="cat-pl-b">{cat_play_b.to_svg_paths(S)}</g>
    <g class="cat-hup">{cat_hop_up.to_svg_paths(S)}</g>
    <g class="cat-win-a">{cat_win_a.to_svg_paths(S)}</g>
    <g class="cat-win-b">{cat_win_b.to_svg_paths(S)}</g>
    <g class="cat-slp-1">{cat_sleep_1.to_svg_paths(S)}</g>
    <g class="cat-slp-2">{cat_sleep_2.to_svg_paths(S)}</g>
    <g class="cat-zzz-wrap">
      <g class="zz-1">{zzz_1.to_svg_paths(S)}</g>
      <g class="zz-2">{zzz_2.to_svg_paths(S)}</g>
      <g class="zz-3">{zzz_3.to_svg_paths(S)}</g>
    </g>

    <g class="desk-mug-wrap">
      {desk_mug.to_svg_paths(S)}
      <g class="st-1">{st1.to_svg_paths(S)}</g>
      <g class="st-2">{st2.to_svg_paths(S)}</g>
      <g class="st-3">{st3.to_svg_paths(S)}</g>
    </g>

    <g class="plush-heart">{heart_cv.to_svg_paths(S)}</g>

    <g id="dev-chair-base">{cv_dev_lower.to_svg_paths(S)}</g>
    <g class="dev-f1">{cv_dev_code1.to_svg_paths(S)}</g>
    <g class="dev-f2">{cv_dev_code2.to_svg_paths(S)}</g>
    <g class="dev-lift">{cv_dev_sip_lift.to_svg_paths(S)}</g>
    <g class="dev-drink">{cv_dev_sip_drk.to_svg_paths(S)}</g>
    <g class="dev-gl">{cv_dev_glance.to_svg_paths(S)}</g>

    <g class="beam-morning">
      <polygon points="592,20 744,20 822,136 654,136" fill="url(#beam-morn-grad)"/>
    </g>
    <g class="beam-noon">
      <polygon points="592,20 744,20 756,136 582,136" fill="url(#beam-noon-grad)"/>
    </g>
    <g class="beam-sunset">
      <polygon points="592,20 744,20 662,136 496,136" fill="url(#beam-sunset-grad)"/>
    </g>

    <g class="night-room">
      <rect x="240" y="0" width="600" height="188" fill="#070B18" opacity="0.28"/>
      <rect x="418" y="60" width="78" height="2" fill="#FFE8A8" shape-rendering="crispEdges"/>
      <polygon points="416,62 498,62 558,136 376,136" fill="url(#shelf-lamp-cone)"/>
      <ellipse cx="364" cy="110" rx="28" ry="22" fill="url(#pc-glass-glow)"/>
      <ellipse cx="480" cy="40" rx="54" ry="26" fill="url(#plush-glow)"/>
    </g>

    <rect x="0" y="0" width="840" height="188" fill="url(#left-fade)"/>
  </g>"""

    extra_defs = f"""
    <clipPath id="banner-clip"><rect x="1" y="1" width="838" height="187"/></clipPath>
    <clipPath id="win-clip"><rect x="{wx_px}" y="{wy_px}" width="{ww_px}" height="{wh_px}"/></clipPath>
    <linearGradient id="left-fade" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#0D0E10" stop-opacity="1"/>
      <stop offset="28%" stop-color="#0D0E10" stop-opacity="0.98"/>
      <stop offset="36%" stop-color="#0D0E10" stop-opacity="0.72"/>
      <stop offset="44%" stop-color="#0D0E10" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="beam-morn-grad" x1="0.2" y1="0" x2="0.85" y2="1">
      <stop offset="0%" stop-color="#FFF0C8" stop-opacity="0.20"/>
      <stop offset="68%" stop-color="#FFE4A8" stop-opacity="0.10"/>
      <stop offset="100%" stop-color="#FFE4A8" stop-opacity="0.01"/>
    </linearGradient>
    <linearGradient id="beam-noon-grad" x1="0.5" y1="0" x2="0.5" y2="1">
      <stop offset="0%" stop-color="#FFF8E3" stop-opacity="0.22"/>
      <stop offset="72%" stop-color="#FFF8E3" stop-opacity="0.13"/>
      <stop offset="100%" stop-color="#FFF8E3" stop-opacity="0.02"/>
    </linearGradient>
    <linearGradient id="beam-sunset-grad" x1="0.85" y1="0" x2="0.2" y2="1">
      <stop offset="0%" stop-color="#F29E5E" stop-opacity="0.24"/>
      <stop offset="68%" stop-color="#E87D55" stop-opacity="0.11"/>
      <stop offset="100%" stop-color="#E06C50" stop-opacity="0.01"/>
    </linearGradient>
    <linearGradient id="shelf-lamp-cone" x1="0.5" y1="0" x2="0.5" y2="1">
      <stop offset="0%" stop-color="#FFE094" stop-opacity="0.34"/>
      <stop offset="65%" stop-color="#FFD075" stop-opacity="0.14"/>
      <stop offset="100%" stop-color="#FFD075" stop-opacity="0.02"/>
    </linearGradient>
    <radialGradient id="pc-glass-glow" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#4EE6C2" stop-opacity="0.16"/>
      <stop offset="100%" stop-color="#4EE6C2" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="plush-glow" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#FFE0B5" stop-opacity="0.18"/>
      <stop offset="100%" stop-color="#FFE0B5" stop-opacity="0"/>
    </radialGradient>"""

    return banner_svg, extra_defs, anim_css


# ---------------------------------------------------------------------------
# BANNER THEME 2: STANDALONE PIXEL SCENERY (Option A Alternate Theme)
# ---------------------------------------------------------------------------
def build_scenery_banner():
    COLS, ROWS, S = 420, 94, 2
    WATER_Y = 68
    pivot_x, pivot_y, orbit_r = 612, 138, 96

    def far_h(x):
        return (
            55.0
            - 18.0 * math.exp(-((x - 278) / 52.0) ** 2)
            - 13.0 * math.exp(-((x - 362) / 42.0) ** 2)
            - 8.0 * math.exp(-((x - 196) / 40.0) ** 2)
            - 1.8 * math.sin(x * 0.05)
        )

    def near_h(x):
        return (
            64.0
            - 12.0 * math.exp(-((x - 232) / 44.0) ** 2)
            - 16.5 * math.exp(-((x - 336) / 52.0) ** 2)
            - 7.5 * math.exp(-((x - 404) / 30.0) ** 2)
            - 1.2 * math.cos(x * 0.075)
        )

    far_ridge = PixelCanvas(COLS, ROWS)
    near_ridge = PixelCanvas(COLS, ROWS)
    cabin_lit = PixelCanvas(COLS, ROWS)
    for x in range(110, COLS):
        fy = int(round(far_h(x)))
        for y in range(max(0, fy), WATER_Y):
            far_ridge.px(x, y, "#1E2A45")
        ny = int(round(near_h(x)))
        for y in range(max(0, ny), WATER_Y):
            near_ridge.px(x, y, "#111728")

    groves = [
        (195, 7), (201, 10), (208, 8), (214, 5),
        (252, 8), (259, 6), (266, 10), (272, 7),
        (296, 6), (303, 9), (309, 5),
        (356, 8), (363, 11), (371, 9), (378, 6),
        (398, 9), (405, 7), (412, 10),
    ]
    for tx, th in groves:
        ny = int(round(near_h(tx)))
        top = ny - th
        near_ridge.px(tx, top, "#111728")
        for lv in range(1, th + 1):
            half = 1 if lv <= 2 else (2 if lv <= 5 else (3 if lv <= 8 else 4))
            near_ridge.rect(tx - half, top + lv, half * 2 + 1, 1, "#111728")

    cy = int(round(near_h(336))) - 7
    near_ridge.rect(330, cy + 2, 12, 6, "#111728")
    near_ridge.rect(328, cy + 2, 16, 2, "#24304D")
    near_ridge.rect(331, cy, 10, 2, "#24304D")
    near_ridge.rect(339, cy - 3, 2, 4, "#111728")
    cabin_lit.rect(334, cy + 4, 4, 3, "#FFD275")

    for x in range(364, COLS):
        sy = ROWS - 1 - int((x - 364) * 0.14)
        for y in range(sy, ROWS):
            near_ridge.px(x, y, "#0B0F1A")

    stars_a = PixelCanvas(COLS, ROWS)
    stars_b = PixelCanvas(COLS, ROWS)
    for sx, sy in [(184, 9), (212, 16), (244, 8), (272, 19), (306, 11), (340, 14), (376, 9), (402, 17), (228, 26), (358, 25)]:
        stars_a.rect(sx, sy, 1, 1, "#F2F5FF")
    for sx, sy in [(258, 12), (388, 13)]:
        stars_a.rect(sx - 1, sy, 3, 1, "#FFFFFF")
        stars_a.rect(sx, sy - 1, 1, 3, "#FFFFFF")
    for sx, sy in [(198, 18), (236, 13), (288, 16), (324, 8), (364, 19), (396, 11)]:
        stars_b.rect(sx, sy, 1, 1, "#B8C7E8")

    clouds = PixelCanvas(COLS, ROWS)
    c_big = [".....CCCCCCCC......", "...CCCCCCCCCCCC....", ".CCCCCCCCCCCCCCCC..", "..SSSSSSSSSSSSSS..."]
    c_med = ["...CCCCCC...", ".CCCCCCCCCC.", "..SSSSSSSS.."]
    clouds.sprite(194, 16, c_big, {"C": "#F2F5FA", "S": "#BCC8DB"})
    clouds.sprite(296, 22, c_med, {"C": "#F2F5FA", "S": "#BCC8DB"})
    clouds.sprite(366, 14, c_med, {"C": "#F2F5FA", "S": "#BCC8DB"})

    sun_cv = PixelCanvas(12, 12)
    sun_cv.sprite(0, 0, [
        "....OOOO....", "..OOYYYYOO..", ".OYYYYYYYYO.", ".OYYWWWWYYO.",
        "OYYWWWWWWYYO", "OYYWWWWWWYYO", "OYYWWWWWWYYO", "OYYWWWWWWYYO",
        ".OYYWWWWYYO.", ".OYYYYYYYYO.", "..OOYYYYOO..", "....OOOO....",
    ], {"O": "#F2B65A", "Y": "#FFE285", "W": "#FFF9DB"})
    sun_paths = sun_cv.to_svg_paths(S, ox=-12, oy=-12)

    moon_cv = PixelCanvas(12, 12)
    moon_cv.sprite(0, 0, [
        ".....MMMM...", "...MMMMM....", "..MMMM......", ".MMMM.......",
        "MMMM........", "MMM.........", "MMM.........", "MMMM........",
        ".MMMM.......", "..MMMM......", "...MMMMM....", ".....MMMM...",
    ], {"M": "#F2EFE0"})
    moon_paths = moon_cv.to_svg_paths(S, ox=-12, oy=-12)

    shimmer = PixelCanvas(COLS, ROWS)
    for ry in range(WATER_Y + 3, ROWS - 2, 3):
        shimmer.rect(240 + (ry % 7) * 8, ry, 28, 1, "#FFFFFF")
        shimmer.rect(318 - (ry % 5) * 6, ry, 22, 1, "#FFFFFF")

    anim_css = """
    .sky-noon, .sky-sunset, .sky-night, .stars-a, .stars-b, .cabin-lit { opacity: 0; }
    #sc-wheel {
      transform-origin: 0px 0px;
      animation: sc-orbit 20s linear infinite;
    }
    @keyframes sc-orbit {
      0%   { transform: rotate(-72deg); }
      25%  { transform: rotate(0deg); }
      50%  { transform: rotate(62deg); }
      75%  { transform: rotate(192deg); }
      100% { transform: rotate(288deg); }
    }
    #sc-moon-up {
      transform-origin: 0px 0px;
      animation: sc-mcounter 20s linear infinite;
    }
    @keyframes sc-mcounter {
      0%   { transform: rotate(72deg); }
      25%  { transform: rotate(0deg); }
      50%  { transform: rotate(-62deg); }
      75%  { transform: rotate(-192deg); }
      100% { transform: rotate(-288deg); }
    }
    .sky-morning { animation: sk-morn 20s linear infinite; }
    .sky-noon    { animation: sk-noon 20s linear infinite; }
    .sky-sunset  { animation: sk-suns 20s linear infinite; }
    .sky-night   { animation: sk-nigh 20s linear infinite; }
    @keyframes sk-morn { 0%, 10% { opacity: 1; } 22%, 88% { opacity: 0; } 96%, 100% { opacity: 1; } }
    @keyframes sk-noon { 0%, 12% { opacity: 0; } 22%, 38% { opacity: 1; } 48%, 100% { opacity: 0; } }
    @keyframes sk-suns { 0%, 38% { opacity: 0; } 48%, 58% { opacity: 1; } 68%, 100% { opacity: 0; } }
    @keyframes sk-nigh { 0%, 56% { opacity: 0; } 66%, 88% { opacity: 1; } 96%, 100% { opacity: 0; } }
    .sc-clouds { animation: sc-drift 26s linear infinite, sc-cf 20s linear infinite; }
    @keyframes sc-drift { 0% { transform: translateX(-56px); } 100% { transform: translateX(96px); } }
    @keyframes sc-cf    { 0%, 52% { opacity: 0.78; } 64%, 88% { opacity: 0.20; } 100% { opacity: 0.78; } }
    .stars-a { animation: sk-nigh 20s linear infinite; }
    .stars-b { animation: sk-nigh 20s linear infinite; }
    .twk-a   { animation: twk-op 2.4s steps(2) infinite; }
    .twk-b   { animation: twk-op 2.4s steps(2) 1.2s infinite; }
    @keyframes twk-op { 0%, 100% { opacity: 1; } 50% { opacity: 0.42; } }
    .cabin-lit { animation: cab-on 20s linear infinite; }
    @keyframes cab-on { 0%, 46% { opacity: 0; } 56%, 88% { opacity: 1; } 96%, 100% { opacity: 0; } }
    .shimmer { animation: shim 3.2s steps(3) infinite; opacity: 0.22; }
    @keyframes shim { 0%, 100% { transform: translateX(0px); } 50% { transform: translateX(6px); } }
    @media (prefers-reduced-motion: reduce) {
      * { animation: none !important; }
      .sky-morning, .sky-noon, .sky-sunset { opacity: 0 !important; }
      .sky-night, .stars-a, .cabin-lit { opacity: 1 !important; }
      #sc-wheel { transform: rotate(180deg) !important; }
      #sc-moon-up { transform: rotate(-180deg) !important; }
    }"""

    banner_svg = f"""
  <g id="banner-scene" clip-path="url(#banner-clip)">
    <rect x="0" y="0" width="840" height="188" fill="#0D0E10"/>

    <g class="sky-morning">
      {build_sky_bands_svg(220, 0, 620, 136, ["#416896", "#6D9BC1", "#B7C5BE", "#EBC196"])}
      {build_sky_bands_svg(220, 136, 620, 52, ["#B0998E", "#6F89A8", "#47658A"])}
    </g>
    <g class="sky-noon">
      {build_sky_bands_svg(220, 0, 620, 136, ["#2964AB", "#4B90CE", "#82BBE3", "#C2E2F2"])}
      {build_sky_bands_svg(220, 136, 620, 52, ["#6DA8D6", "#4A82B8", "#2E5E91"])}
    </g>
    <g class="sky-sunset">
      {build_sky_bands_svg(220, 0, 620, 136, ["#241F45", "#6B385C", "#C96552", "#F0AA67"])}
      {build_sky_bands_svg(220, 136, 620, 52, ["#B56254", "#663653", "#2E2242"])}
    </g>
    <g class="sky-night">
      {build_sky_bands_svg(220, 0, 620, 136, ["#0A0F21", "#121C38", "#1B2A4D", "#253961"])}
      {build_sky_bands_svg(220, 136, 620, 52, ["#1A294A", "#111B36", "#0A1024"])}
    </g>

    <g class="stars-a"><g class="twk-a">{stars_a.to_svg_paths(S)}</g></g>
    <g class="stars-b"><g class="twk-b">{stars_b.to_svg_paths(S)}</g></g>

    <g clip-path="url(#sky-clip)">
      <g transform="translate({pivot_x}, {pivot_y})">
        <g id="sc-wheel">
          <g transform="translate(0, {-orbit_r})">{sun_paths}</g>
          <g transform="translate(0, {orbit_r})">
            <g id="sc-moon-up">{moon_paths}</g>
          </g>
        </g>
      </g>
    </g>

    <g class="sc-clouds">{clouds.to_svg_paths(S)}</g>
    <g id="far-ridge">{far_ridge.to_svg_paths(S)}</g>
    <g id="near-ridge">{near_ridge.to_svg_paths(S)}</g>
    <g class="cabin-lit">{cabin_lit.to_svg_paths(S)}</g>
    <g class="shimmer">{shimmer.to_svg_paths(S)}</g>

    <rect x="0" y="0" width="840" height="188" fill="url(#left-fade)"/>
  </g>"""

    extra_defs = """
    <clipPath id="banner-clip"><rect x="1" y="1" width="838" height="187"/></clipPath>
    <clipPath id="sky-clip"><rect x="220" y="1" width="619" height="135"/></clipPath>
    <linearGradient id="left-fade" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#0D0E10" stop-opacity="1"/>
      <stop offset="30%" stop-color="#0D0E10" stop-opacity="0.98"/>
      <stop offset="41%" stop-color="#0D0E10" stop-opacity="0.72"/>
      <stop offset="51%" stop-color="#0D0E10" stop-opacity="0"/>
    </linearGradient>"""

    return banner_svg, extra_defs, anim_css


# ---------------------------------------------------------------------------
# Responsive Telemetry Deck Helpers (Cross-OS / Apple WebKit Safe)
# ---------------------------------------------------------------------------
def wrap_projects_col1(projects, max_chars=40):
    """
    Wraps project names cleanly across lines inside Col 1 (284px inner width).
    Long single project names receive their own full row and are smoothly clipped
    by the right-edge #0D0E10 SVG fadeout scrim rather than hard-truncated with '...'.
    """
    clean = [str(p).strip() for p in (projects or []) if str(p).strip()]
    if not clean:
        return ["—"]
    lines = []
    cur = ""
    for p in clean:
        sep = " · " if cur else ""
        if cur and len(cur) + len(sep) + len(p) > max_chars:
            lines.append(cur)
            cur = p
        else:
            cur = f"{cur}{sep}{p}" if cur else p
    if cur:
        lines.append(cur)
    return lines or ["—"]


def layout_single_column(items, resolver, start_x, start_y, row_h=28, icon_sz=16):
    """Single-column vertical icon list in exact usage order — zero cross-OS collisions."""
    clean = [str(x).strip() for x in (items or []) if str(x).strip()]
    if not clean:
        return f'      <text x="{start_x}" y="{start_y}" class="m-sub">—</text>', start_y + row_h
    parts = []
    cur_y = start_y
    icon_y_off = icon_sz - 3
    text_x = start_x + icon_sz + 7
    for name in clean:
        ic = resolver.resolve(name)
        parts.append(
            f'\n      <image href="{ic}" x="{start_x}" y="{cur_y - icon_y_off}" width="{icon_sz}" height="{icon_sz}"/>'
            f'\n      <text x="{text_x}" y="{cur_y}" class="m-label-sm">{html.escape(name)}</text>'
        )
        cur_y += row_h
    return "".join(parts), cur_y


def layout_env_safe(items, resolver, start_x, start_y, col_w=185, row_h=28, icon_sz=16, max_short_chars=16):
    """
    Apple-safe ENVIRONMENT layout inside the 370px right column:
      - OS names (<= 16 chars) pair cleanly in 2 generous 185px columns on any OS font.
      - Any longer OS name (> 16 chars) drops cleanly to its own full row after paired rows.
    """
    clean = [str(x).strip() for x in (items or []) if str(x).strip()]
    if not clean:
        return f'      <text x="{start_x}" y="{start_y}" class="m-sub">—</text>', start_y + row_h

    short_items = [x for x in clean if len(x) <= max_short_chars]
    long_items = [x for x in clean if len(x) > max_short_chars]

    parts = []
    cur_y = start_y
    icon_y_off = icon_sz - 3
    tx_off = icon_sz + 7
    for idx in range(0, len(short_items), 2):
        a = short_items[idx]
        ic_a = resolver.resolve(a)
        parts.append(
            f'\n      <image href="{ic_a}" x="{start_x}" y="{cur_y - icon_y_off}" width="{icon_sz}" height="{icon_sz}"/>'
            f'\n      <text x="{start_x + tx_off}" y="{cur_y}" class="m-label-sm">{html.escape(a)}</text>'
        )
        if idx + 1 < len(short_items):
            b = short_items[idx + 1]
            ic_b = resolver.resolve(b)
            parts.append(
                f'\n      <image href="{ic_b}" x="{start_x + col_w}" y="{cur_y - icon_y_off}" width="{icon_sz}" height="{icon_sz}"/>'
                f'\n      <text x="{start_x + col_w + tx_off}" y="{cur_y}" class="m-label-sm">{html.escape(b)}</text>'
            )
        cur_y += row_h

    for name in long_items:
        ic = resolver.resolve(name)
        parts.append(
            f'\n      <image href="{ic}" x="{start_x}" y="{cur_y - icon_y_off}" width="{icon_sz}" height="{icon_sz}"/>'
            f'\n      <text x="{start_x + tx_off}" y="{cur_y}" class="m-label-sm">{html.escape(name)}</text>'
        )
        cur_y += row_h

    return "".join(parts), cur_y


# ---------------------------------------------------------------------------
# Full Profile Widget / Standalone Deck Assembler (Tier 2B + Option A Header)
# ---------------------------------------------------------------------------
def generate_profile_svg(waka_stats, gh_stats, theme_name="dev_room", allow_icon_fetch=True):
    resolver = IconResolver(allow_fetch=allow_icon_fetch)

    is_deck_only = theme_name in WEBP_THEMES
    W = 840
    ART_H = 0 if is_deck_only else 188
    MONO = "ui-monospace, 'SFMono-Regular', 'JetBrains Mono', Menlo, Consolas, 'DejaVu Sans Mono', monospace"
    SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
    SERIF = "Georgia, 'Times New Roman', serif"

    handle = "FRTZHAHN"
    subtitle = "Aldrin / Computer Science · UCC"
    quote_l1 = '"The sole meaning of life'
    quote_l2 = 'is to serve humanity."'
    quote_attr = "— Leo Tolstoy, A Confession."

    # Normalize live WakaTime telemetry
    langs_raw = waka_stats.get("languages", []) or []
    languages = []
    for entry in langs_raw[:10]:
        if isinstance(entry, dict):
            lname = str(entry.get("name", "Other")).strip() or "Other"
            lpct = float(entry.get("percent", 0.0) or 0.0)
            languages.append((lname, lpct))
    if not languages:
        languages = [("Other", 100.0)]

    editors = [
        (e.get("name") if isinstance(e, dict) else str(e)).strip()
        for e in (waka_stats.get("editors", []) or [])
    ]
    editors = [e for e in editors if e]

    # Strictly WakaTime-driven operating systems (never recycled static OS lists)
    os_list = [
        (o.get("name") if isinstance(o, dict) else str(o)).strip()
        for o in (waka_stats.get("operating_systems", []) or [])
    ]
    os_list = [o for o in os_list if o]

    projects = [
        (p.get("name") if isinstance(p, dict) else str(p)).strip()
        for p in (waka_stats.get("projects", []) or [])
    ]
    projects = [p for p in projects if p][:8]

    weekly_raw = waka_stats.get("human_readable_total_including_other_language", "0 secs")
    daily_raw = waka_stats.get("human_readable_daily_average_including_other_language", "0 secs")
    weekly_total = format_duration_compact(weekly_raw, per_day=False)
    daily_avg = format_duration_compact(daily_raw, per_day=True)

    pr_pct = int(round(float(gh_stats.get("pr_pct", 80.0))))
    issue_pct = int(round(float(gh_stats.get("issue_pct", 100.0))))
    streak_days = int(gh_stats.get("streak_days", 19))

    banner_svg, extra_defs, anim_css = "", "", ""
    if not is_deck_only:
        if theme_name == "scenery":
            banner_svg, extra_defs, anim_css = build_scenery_banner()
        else:
            banner_svg, extra_defs, anim_css = build_dev_room_banner()

    # ---------------- Balanced 2-Column Telemetry Deck (Tier 2B) ----------------
    deck_top = ART_H + 30

    # Left Column (x=26..396, 370px): LANGUAGES FOR 7 DAYS + MY WORKING SPACE
    lang_rows = []
    yL = deck_top + 30
    for lname, lpct in languages:
        ic = resolver.resolve(lname)
        blocks = 20
        filled = max(1, min(blocks, int(round(blocks * (lpct / 100.0))))) if lpct > 0 else 0
        segs = []
        for i in range(blocks):
            bx = 194 + i * 7
            is_on = i < filled
            fill = "#EAE8E1" if is_on else "#323640"
            h_px = 10 if is_on else 4
            y_off = (yL - 10) if is_on else (yL - 7)
            segs.append(
                f'<rect x="{bx}" y="{y_off}" width="5" height="{h_px}" fill="{fill}" shape-rendering="crispEdges"/>'
            )
        lang_rows.append(
            f'\n      <image href="{ic}" x="26" y="{yL - 13}" width="16" height="16"/>'
            f'\n      <g clip-path="url(#clip-lang-name)"><text x="50" y="{yL}" class="m-label">{html.escape(lname)}</text></g>'
            f'\n      {"".join(segs)}'
            f'\n      <text x="396" y="{yL}" text-anchor="end" class="m-num">{lpct:.1f}%</text>'
        )
        yL += 31

    yL_div = yL + 6
    yL_ws_hdr = yL_div + 24
    ws_svg, yL_after_ws = layout_single_column(editors, resolver, start_x=26, start_y=yL_ws_hdr + 27, row_h=28, icon_sz=16)
    left_bottom = yL_after_ws + 6

    # Right Column (x=444..814, 370px): GITHUB STATS + CODING METRICS + CURRENTLY WORKING ON + ENVIRONMENT
    yR_stats = deck_top
    yR_metrics = deck_top + 118
    yR_div2 = yR_metrics + 76
    yR_proj = yR_div2 + 24
    proj_lines = wrap_projects_col1(projects, max_chars=43)
    proj_svg_parts = []
    yp = yR_proj + 26
    for pline in proj_lines:
        proj_svg_parts.append(f'    <text x="444" y="{yp}" class="m-label">{html.escape(pline)}</text>')
        yp += 23

    yR_div3 = yp + 4
    yR_env = yR_div3 + 24
    env_svg, right_bottom = layout_env_safe(os_list, resolver, start_x=444, start_y=yR_env + 26, col_w=185, row_h=28, icon_sz=16, max_short_chars=16)

    total_h = max(left_bottom + 14, right_bottom + 14)

    fade_defs = f"""
    <clipPath id="clip-lang-name"><rect x="50" y="{ART_H}" width="136" height="{total_h - ART_H}"/></clipPath>
    <clipPath id="clip-left-full"><rect x="26" y="{ART_H}" width="374" height="{total_h - ART_H}"/></clipPath>
    <clipPath id="clip-right-full"><rect x="444" y="{ART_H}" width="374" height="{total_h - ART_H}"/></clipPath>
    <linearGradient id="fade-right-dark" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#0D0E10" stop-opacity="0"/>
      <stop offset="70%" stop-color="#0D0E10" stop-opacity="0.82"/>
      <stop offset="100%" stop-color="#0D0E10" stop-opacity="1"/>
    </linearGradient>"""

    header_block = ""
    top_divider = ""
    if not is_deck_only:
        wm_path = bitmap_wordmark_path(handle, 26, 20, scale=4, letter_gap=1)
        header_block = f"""
{banner_svg}

  <path d="{wm_path}" fill="#EAE8E1" shape-rendering="crispEdges"/>
  <text x="26" y="70" class="sub">{html.escape(subtitle)}</text>

  <line x1="26" y1="88" x2="26" y2="162" stroke="#4D525E" stroke-width="2" shape-rendering="crispEdges"/>
  <text x="38" y="106" class="quote-text">{html.escape(quote_l1)}</text>
  <text x="38" y="127" class="quote-text">{html.escape(quote_l2)}</text>
  <text x="38" y="152" class="quote-attr">{html.escape(quote_attr)}</text>"""
        top_divider = f'\n  <line x1="0" y1="{ART_H + 0.5}" x2="{W}" y2="{ART_H + 0.5}" stroke="#2A2D33" stroke-width="1" shape-rendering="crispEdges"/>'

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{total_h}" viewBox="0 0 {W} {total_h}">
  <defs>
{extra_defs}
{fade_defs}
  </defs>
  <style>
    text {{ font-family: {MONO}; }}
    .sub {{ fill: #B0B4BE; font-size: 13.5px; }}
    .quote-text {{ font-family: {SERIF}; font-style: italic; fill: #E5E2D8; font-size: 15.5px; letter-spacing: 0.1px; }}
    .quote-attr {{ font-family: {MONO}; fill: #8F94A0; font-size: 11.5px; letter-spacing: 0.2px; }}
    .hdr {{ fill: #7E8390; font-size: 11.5px; font-weight: 600; letter-spacing: 1.1px; }}
    .m-label {{ fill: #EAE8E1; font-size: 13.5px; }}
    .m-label-sm {{ fill: #E0DDD4; font-size: 13.5px; }}
    .m-sub {{ fill: #868B97; font-size: 12.5px; }}
    .m-num {{ fill: #B8B5AC; font-size: 13px; }}
    .kpi {{ fill: #EAE8E1; font-size: 26px; font-weight: 700; letter-spacing: -0.6px; }}
    .kpi-lbl {{ font-family: {SANS}; fill: #828794; font-size: 11px; font-weight: 600; letter-spacing: 0.5px; }}
{anim_css}
  </style>

  <rect x="0.5" y="0.5" width="{W - 1}" height="{total_h - 1}" fill="#0D0E10" stroke="#2A2D33" stroke-width="1" shape-rendering="crispEdges"/>{header_block}{top_divider}
  <line x1="420.5" y1="{ART_H}" x2="420.5" y2="{total_h}" stroke="#23262B" stroke-width="1" shape-rendering="crispEdges"/>

  <text x="26" y="{deck_top}" class="hdr">LANGUAGES FOR 7 DAYS</text>
{"".join(lang_rows)}
  <rect x="168" y="{deck_top + 10}" width="18" height="{max(1, yL - deck_top)}" fill="url(#fade-right-dark)"/>

  <line x1="26" y1="{yL_div}.5" x2="396" y2="{yL_div}.5" stroke="#23262B" stroke-width="1" shape-rendering="crispEdges"/>
  <text x="26" y="{yL_ws_hdr}" class="hdr">MY WORKING SPACE</text>
  <g clip-path="url(#clip-left-full)">
{ws_svg}
  </g>
  <rect x="372" y="{yL_ws_hdr + 6}" width="28" height="{max(1, left_bottom - yL_ws_hdr)}" fill="url(#fade-right-dark)"/>

  <text x="444" y="{yR_stats}" class="hdr">GITHUB STATS</text>
  <text x="444" y="{yR_stats + 42}" class="kpi">{pr_pct}%</text>
  <text x="444" y="{yR_stats + 61}" class="kpi-lbl">PULL REQUESTS</text>
  <text x="444" y="{yR_stats + 75}" class="kpi-lbl">MERGED</text>
  <text x="594" y="{yR_stats + 42}" class="kpi">{issue_pct}%</text>
  <text x="594" y="{yR_stats + 61}" class="kpi-lbl">CLOSED</text>
  <text x="594" y="{yR_stats + 75}" class="kpi-lbl">ISSUES</text>
  <text x="728" y="{yR_stats + 42}" class="kpi">{streak_days}d</text>
  <text x="728" y="{yR_stats + 61}" class="kpi-lbl">COMMIT</text>
  <text x="728" y="{yR_stats + 75}" class="kpi-lbl">STREAK</text>

  <line x1="444" y1="{yR_metrics - 22}.5" x2="814" y2="{yR_metrics - 22}.5" stroke="#23262B" stroke-width="1" shape-rendering="crispEdges"/>
  <text x="444" y="{yR_metrics}" class="hdr">CODING METRICS</text>
  <text x="444" y="{yR_metrics + 30}" class="m-sub">WEEKLY</text>
  <text x="814" y="{yR_metrics + 30}" text-anchor="end" class="m-label">{html.escape(weekly_total)}</text>
  <text x="444" y="{yR_metrics + 58}" class="m-sub">DAILY AVG</text>
  <text x="814" y="{yR_metrics + 58}" text-anchor="end" class="m-label">{html.escape(daily_avg)}</text>

  <line x1="444" y1="{yR_div2}.5" x2="814" y2="{yR_div2}.5" stroke="#23262B" stroke-width="1" shape-rendering="crispEdges"/>
  <text x="444" y="{yR_proj}" class="hdr">CURRENTLY WORKING ON</text>
  <g clip-path="url(#clip-right-full)">
{chr(10).join(proj_svg_parts)}
  </g>
  <rect x="790" y="{yR_proj + 6}" width="28" height="{max(1, yp - yR_proj)}" fill="url(#fade-right-dark)"/>

  <line x1="444" y1="{yR_div3}.5" x2="814" y2="{yR_div3}.5" stroke="#23262B" stroke-width="1" shape-rendering="crispEdges"/>
  <text x="444" y="{yR_env}" class="hdr">ENVIRONMENT</text>
  <g clip-path="url(#clip-right-full)">
{env_svg}
  </g>
  <rect x="790" y="{yR_env + 6}" width="28" height="{max(1, right_bottom - yR_env)}" fill="url(#fade-right-dark)"/>
</svg>
"""

    ET.fromstring(svg)
    resolver.save_if_dirty()
    return svg, total_h


def sync_readme_widget(theme_name, readme_path=README_PATH):
    """Updates only the managed widget block between PROFILE_WIDGET markers in README.md."""
    if not os.path.exists(readme_path):
        return False
    raw = open(readme_path, "r", encoding="utf-8").read()
    start_marker = "<!-- PROFILE_WIDGET:START -->"
    end_marker = "<!-- PROFILE_WIDGET:END -->"
    if start_marker not in raw or end_marker not in raw:
        return False

    if theme_name in WEBP_THEMES:
        banner_src = WEBP_THEMES[theme_name]
        block = (
            f"{start_marker}\n"
            f'<a href="https://wakatime.com/@frtzhahn">'
            f'<img src="{banner_src}" width="100%" alt="aldrin@frtzhahn banner" />'
            f'<img src="./profile_stats.svg" width="100%" alt="aldrin@frtzhahn terminal dashboard" />'
            f"</a>\n"
            f"{end_marker}"
        )
    else:
        block = (
            f"{start_marker}\n"
            f'<a href="https://wakatime.com/@frtzhahn">\n'
            f'<img src="./profile.svg" width="100%" alt="aldrin@frtzhahn terminal dashboard" />\n'
            f"</a>\n"
            f"{end_marker}"
        )

    pattern = re.compile(re.escape(start_marker) + r".*?" + re.escape(end_marker), flags=re.S)
    updated = pattern.sub(lambda _m: block, raw, count=1)
    if updated != raw:
        with open(readme_path, "w", encoding="utf-8") as f:
            f.write(updated)
        return True
    return False


def main(argv=None):
    parser = argparse.ArgumentParser(description="Generate animated native SVG GitHub profile widget.")
    parser.add_argument("--theme", choices=list(ALL_THEMES), default=None, help="Override banner_theme from theme.json")
    parser.add_argument("--stats", default=None, help="Optional path to WakaTime stats JSON")
    parser.add_argument("--output", default=None, help="Output SVG path (defaults to profile.svg or profile_stats.svg)")
    parser.add_argument("--no-fetch", action="store_true", help="Disable remote icon CDN lookup")
    parser.add_argument("--no-readme", action="store_true", help="Skip syncing README.md widget block")
    args = parser.parse_args(argv)

    theme_name = load_theme_name(args.theme)
    waka_stats = load_wakatime_stats(args.stats)
    gh_stats = fetch_github_stats()

    default_out = (
        os.path.join(REPO_ROOT, "profile_stats.svg")
        if theme_name in WEBP_THEMES
        else os.path.join(REPO_ROOT, "profile.svg")
    )
    out_path = args.output or default_out

    svg_markup, total_h = generate_profile_svg(
        waka_stats=waka_stats,
        gh_stats=gh_stats,
        theme_name=theme_name,
        allow_icon_fetch=not args.no_fetch,
    )

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(svg_markup)
    print(f"Generated {out_path} (theme={theme_name}, size={len(svg_markup):,} bytes, height={total_h}px)")

    if not args.no_readme and args.output is None:
        changed = sync_readme_widget(theme_name)
        if changed:
            print(f"Synced README.md widget block for theme={theme_name}")


if __name__ == "__main__":
    main()
