"""Rebuild the open source contributions section of the profile README.

Finds every merged (and open) pull request by USER in repositories the user
does not own, groups them by repository and writes an HTML table between the
CONTRIBUTIONS:START / CONTRIBUTIONS:END markers in README.md.

Runs in GitHub Actions (see .github/workflows/update-contributions.yml) and
locally:  GITHUB_TOKEN=$(gh auth token) python scripts/update_contributions.py
Standard library only.
"""

from __future__ import annotations

import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from collections import OrderedDict
from pathlib import Path

USER = "aryamangodara"
# Only PRs created on or after this date are listed (drops old practice PRs).
SINCE = "2026-01-01"
# Owners whose repositories are skipped besides your own (e.g. friends' repos).
EXCLUDE_OWNERS = {USER.lower()}
MAX_PRS_PER_REPO = 4

README = Path(__file__).resolve().parent.parent / "README.md"
START = "<!-- CONTRIBUTIONS:START -->"
END = "<!-- CONTRIBUTIONS:END -->"
API = "https://api.github.com"


def get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "profile-readme-updater"})
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def search(qualifiers: str) -> list[dict]:
    q = f"type:pr author:{USER} -user:{USER} created:>={SINCE} {qualifiers}"
    items, page = [], 1
    while True:
        url = f"{API}/search/issues?q={urllib.parse.quote(q)}&per_page=100&page={page}"
        data = get(url)
        items += data["items"]
        if len(items) >= data["total_count"] or not data["items"]:
            return items
        page += 1


def repo_of(item: dict) -> str:
    return item["repository_url"].split("/repos/", 1)[1]


def clean_title(title: str) -> str:
    # "feat(engine): let X do Y" -> "Let X do Y"
    title = re.sub(r"^\w+(\([^)]*\))?!?:\s*", "", title.strip())
    return title[:1].upper() + title[1:]


def code_ticks(text: str) -> str:
    """Escape HTML, then turn `code` spans into <code>."""
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", html.escape(text, quote=False))


def short_count(n: int) -> str:
    return f"{n / 1000:.1f}k".replace(".0k", "k") if n >= 1000 else str(n)


def build() -> str:
    prs = [i for i in search("") if repo_of(i).split("/")[0].lower() not in EXCLUDE_OWNERS]
    in_review = [i for i in prs if i["state"] == "open"]
    # The search index's merged flag can lag, so ask the pulls API for each closed PR.
    merged = []
    for item in prs:
        if item["state"] == "closed":
            pr = get(f"{API}/repos/{repo_of(item)}/pulls/{item['number']}")
            if pr.get("merged_at"):
                item["merged_at"] = pr["merged_at"]
                merged.append(item)
    merged.sort(key=lambda i: i["merged_at"], reverse=True)

    repos: "OrderedDict[str, list[dict]]" = OrderedDict()
    for item in merged:
        repos.setdefault(repo_of(item), []).append(item)

    rows = []
    for full_name, prs in repos.items():
        meta = get(f"{API}/repos/{full_name}")
        owner = meta["owner"]["login"]
        stars = short_count(meta["stargazers_count"])
        links = "<br>".join(
            f'<a href="{p["html_url"]}">{code_ticks(clean_title(p["title"]))}</a>' for p in prs[:MAX_PRS_PER_REPO]
        )
        extra = len(prs) - MAX_PRS_PER_REPO
        if extra > 0:
            more = f"https://github.com/{full_name}/pulls?q=is%3Apr+author%3A{USER}+is%3Amerged"
            links += f'<br><a href="{more}"><sub>+{extra} more</sub></a>'
        rows.append(
            "<tr>\n"
            f'<td align="center" width="96"><a href="{meta["html_url"]}"><img src="https://github.com/{owner}.png?size=96" width="44" alt="{owner}"></a></td>\n'
            f'<td width="260"><a href="{meta["html_url"]}"><b>{html.escape(meta["full_name"])}</b></a><br>'
            f'<sub>⭐ {stars} · {len(prs)} merged</sub></td>\n'
            f"<td>{links}</td>\n"
            "</tr>"
        )

    total, projects = len(merged), len(repos)
    out = [
        f'<p align="center"><b>{total}</b> pull requests merged into <b>{projects}</b> open source projects</p>',
        "",
        '<table align="center">',
        *rows,
        "</table>",
    ]
    if in_review:
        reviews = " · ".join(
            f'<a href="{i["html_url"]}">{html.escape(repo_of(i))}#{i["number"]}</a>' for i in in_review
        )
        out += ["", f'<p align="center"><sub>🔄 In review: {reviews}</sub></p>']
    return "\n".join(out)


def main() -> int:
    text = README.read_text()
    if START not in text or END not in text:
        print("README markers not found", file=sys.stderr)
        return 1
    head, rest = text.split(START, 1)
    _, tail = rest.split(END, 1)
    new = f"{head}{START}\n{build()}\n{END}{tail}"
    if new != text:
        README.write_text(new)
        print("README updated")
    else:
        print("No changes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
