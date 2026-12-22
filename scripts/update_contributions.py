"""Rebuild the open source contributions section of the profile README.

Finds every merged (and open) pull request by USER in repositories the user
does not own, groups them by repository and writes an HTML table between the
CONTRIBUTIONS:START / CONTRIBUTIONS:END markers in README.md. Repositories where
a maintainer landed the user's work with a Co-authored-by credit are listed too.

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
from datetime import datetime
from pathlib import Path

USER = "aryamangodara"
# Name used in Co-authored-by lines.
NAME = "Aryaman Godara"
# Only PRs created on or after this date are listed (drops old practice PRs).
SINCE = "2026-01-01"
# Owners whose repositories are skipped besides your own (e.g. friends' repos).
EXCLUDE_OWNERS = {USER.lower()}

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


def co_authored() -> dict[str, list[dict]]:
    """Commits by other people that credit the user as co-author, by repository."""
    q = f'"Co-authored-by: {NAME}" -user:{USER} committer-date:>={SINCE}'
    url = f"{API}/search/commits?q={urllib.parse.quote(q)}&sort=committer-date&order=desc&per_page=100"
    found: dict[str, list[dict]] = {}
    for item in get(url)["items"]:
        repo = item["repository"]["full_name"]
        author = (item["author"] or {}).get("login", "").lower()
        credited = f"co-authored-by: {NAME} <".lower() in item["commit"]["message"].lower()
        if credited and author != USER.lower() and repo.split("/")[0].lower() not in EXCLUDE_OWNERS:
            found.setdefault(repo, []).append(item)
    return found


def co_authored_link(full_name: str, commits: list[dict]) -> tuple[str, str]:
    """Link to the pull request (or commit) when there is one, else to a commit search."""
    if len(commits) > 1:
        q = urllib.parse.quote(f'repo:{full_name} "Co-authored-by: {NAME}"')
        return f"https://github.com/search?type=commits&amp;q={q}", "View my co-authored commits →"
    title = commits[0]["commit"]["message"].splitlines()[0]
    number = re.search(r"\(#(\d+)\)$", title)
    if number:
        return f"https://github.com/{full_name}/pull/{number[1]}", "View my co-authored PR →"
    return commits[0]["html_url"], "View my co-authored commit →"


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

    # A repository with merged PRs of the user's own keeps its normal row.
    credited = {name: commits for name, commits in co_authored().items() if name not in repos}
    latest = {name: items[0]["merged_at"] for name, items in repos.items()}
    latest |= {name: commits[0]["commit"]["committer"]["date"] for name, commits in credited.items()}

    rows = []
    for full_name in sorted(latest, key=lambda n: datetime.fromisoformat(latest[n]), reverse=True):
        meta = get(f"{API}/repos/{full_name}")
        owner = meta["owner"]["login"]
        stars = short_count(meta["stargazers_count"])
        if full_name in credited:
            link, label = co_authored_link(full_name, credited[full_name])
        else:
            # GitHub's is:merged search sometimes misses a merged PR. Link to it only when it
            # finds them all; otherwise link to all of the user's PRs in the repo.
            indexed = get(
                f"{API}/search/issues?q={urllib.parse.quote(f'repo:{full_name} is:pr author:{USER} is:merged')}&per_page=1"
            )["total_count"]
            merged_q = "+is%3Amerged" if indexed >= len(repos[full_name]) else ""
            link = f"https://github.com/{full_name}/pulls?q=is%3Apr+author%3A{USER}{merged_q}"
            label = "View my merged PRs →"
        rows.append(
            "<tr>\n"
            f'<td align="center" width="96"><a href="{meta["html_url"]}"><img src="https://github.com/{owner}.png?size=96" width="44" alt="{owner}"></a></td>\n'
            f'<td width="300"><a href="{meta["html_url"]}"><b>{html.escape(meta["full_name"])}</b></a><br>'
            f"<sub>⭐ {stars} stars</sub></td>\n"
            f'<td align="center"><a href="{link}">{label}</a></td>\n'
            "</tr>"
        )

    out = [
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
