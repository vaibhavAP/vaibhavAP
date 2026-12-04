"""Builds profile-stats/*.svg cards from public AND private repositories.

Reads with the read-only PROFILE_STATS_TOKEN (passed as GH_TOKEN). Private
repository names are never written out: they appear only as "Private project".
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from html import escape

LOGIN = os.environ["OWNER"]
OUT = "profile-stats"
IST = timezone(timedelta(hours=5, minutes=30))

BG, TITLE, TEXT, ACCENT, MUTED = "#1a1b27", "#70a5fd", "#38bdae", "#bf91f3", "#a9b1d6"
FALLBACK = ["#70a5fd", "#bf91f3", "#38bdae", "#e0af68", "#f7768e", "#9ece6a", "#7dcfff", "#ff9e64"]


def gql(query, **variables):
    args = ["gh", "api", "graphql", "-f", f"query={query}"]
    for k, v in variables.items():
        args += ["-F", f"{k}={v}"]
    res = json.loads(subprocess.run(args, check=True, capture_output=True, text=True).stdout)
    if res.get("errors"):
        print(json.dumps(res["errors"], indent=1), file=sys.stderr)
    return res["data"]


def fetch():
    q = """
    query($l:String!, $cursor:String) {
      user(login:$l) {
        pullRequests { totalCount }
        issues { totalCount }
        contributionsCollection {
          contributionCalendar { weeks { contributionDays { weekday contributionCount } } }
          totalCommitContributions restrictedContributionsCount
          totalPullRequestContributions totalIssueContributions
          totalPullRequestReviewContributions
          commitContributionsByRepository(maxRepositories: 25) {
            repository { name isPrivate owner { login } primaryLanguage { name color } }
            contributions { totalCount }
          }
        }
        repositories(first: 50, after: $cursor, ownerAffiliations: OWNER, isFork: false) {
          totalCount
          pageInfo { hasNextPage endCursor }
          nodes {
            name isPrivate
            primaryLanguage { name color }
            languages(first: 10, orderBy: {field: SIZE, direction: DESC}) { edges { size node { name color } } }
          }
        }
      }
    }"""
    repos, cursor, first = [], None, None
    while True:
        kw = dict(l=LOGIN)
        if cursor:
            kw["cursor"] = cursor
        data = gql(q, **kw)["user"]
        first = first or data
        repos += data["repositories"]["nodes"]
        page = data["repositories"]["pageInfo"]
        if not page["hasNextPage"]:
            break
        cursor = page["endCursor"]
    first["contributionsCollection"]["_user"] = first
    return first["contributionsCollection"], [r for r in repos if r["name"].lower() != LOGIN.lower()]


def card(title, body, height, width=467):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" font-family="Segoe UI, Ubuntu, Helvetica, Arial, sans-serif">'
            f'<rect x="0.5" y="0.5" rx="6" width="{width - 1}" height="{height - 1}" fill="{BG}"/>'
            f'<text x="25" y="38" fill="{TITLE}" font-size="19" font-weight="600">{escape(title)}</text>'
            f'{body}</svg>')


def bars(rows, title, unit, fixed=False):
    """rows: [(label, value, color)] -> horizontal bar card."""
    rows = rows[:8]
    top = max((v for _, v, _ in rows), default=1) or 1
    body, y = [], 70
    for i, (label, value, color) in enumerate(rows):
        color = color or FALLBACK[i % len(FALLBACK)]
        w = max(4, 180 * value / top)
        body.append(f'<text x="25" y="{y + 11}" fill="{TEXT}" font-size="13">{escape(label[:22])}</text>'
                    f'<rect x="185" y="{y}" rx="3" width="{w:.1f}" height="14" fill="{color}"/>'
                    f'<text x="{190 + w:.1f}" y="{y + 11}" fill="{MUTED}" font-size="12">{escape(unit(value))}</text>')
        y += 26
    if not rows:
        body.append(f'<text x="25" y="80" fill="{MUTED}" font-size="13">No data yet</text>')
    return card(title, "".join(body), 70 + 8 * 26 + 14 if fixed else max(y + 14, 110))


def main():
    cc, repos = fetch()
    os.makedirs(OUT, exist_ok=True)
    private = sum(r["isPrivate"] for r in repos)
    commits = cc["totalCommitContributions"] + cc["restrictedContributionsCount"]
    user = cc.pop("_user")
    days = [d for w in cc["contributionCalendar"]["weeks"] for d in w["contributionDays"]]
    total_contrib = sum(d["contributionCount"] for d in days)

    # 1. Stats
    items = [("Contributions (12 months)", total_contrib),
             ("Pull requests (all time)", user["pullRequests"]["totalCount"]),
             ("Issues (all time)", user["issues"]["totalCount"]),
             ("Own projects", f"{len(repos)}  ({len(repos) - private} public, {private} private)")]
    body = "".join(f'<circle cx="31" cy="{72 + i * 30}" r="4" fill="{ACCENT}"/>'
                   f'<text x="45" y="{77 + i * 30}" fill="{TEXT}" font-size="14">{escape(k)}:</text>'
                   f'<text x="240" y="{77 + i * 30}" fill="{MUTED}" font-size="14" font-weight="600">{escape(str(v))}</text>'
                   for i, (k, v) in enumerate(items))
    open(f"{OUT}/stats.svg", "w").write(card("Stats (public + private)", body, 72 + len(items) * 30 + 10))

    # 2. Languages by number of projects
    by_repo, colors = {}, {}
    for r in repos:
        lang = r["primaryLanguage"]
        if lang:
            by_repo[lang["name"]] = by_repo.get(lang["name"], 0) + 1
            colors[lang["name"]] = lang["color"]
    rows = sorted(((k, v, colors.get(k)) for k, v in by_repo.items()), key=lambda x: -x[1])
    open(f"{OUT}/languages-by-project.svg", "w").write(
        bars(rows, "Languages by project", lambda v: f"{v} project{'s' if v != 1 else ''}", fixed=True))

    # 3. Languages by code size
    size = {}
    for r in repos:
        for e in r["languages"]["edges"]:
            size[e["node"]["name"]] = size.get(e["node"]["name"], 0) + e["size"]
            colors[e["node"]["name"]] = e["node"]["color"]
    total = sum(size.values()) or 1
    rows = sorted(((k, v / total * 100, colors.get(k)) for k, v in size.items()), key=lambda x: -x[1])
    open(f"{OUT}/languages-by-code.svg", "w").write(bars(rows, "Languages by code", lambda v: f"{v:.1f}%", fixed=True))

    # 4. Most active projects (commits in the last 12 months); private names hidden
    rows = []
    for c in cc["commitContributionsByRepository"]:
        repo = c["repository"]
        label = "Private project" if repo["isPrivate"] else repo["name"]
        lang = repo["primaryLanguage"] or {}
        rows.append((label, c["contributions"]["totalCount"], lang.get("color")))
    if cc["restrictedContributionsCount"]:
        rows.append(("Company / org repos", cc["restrictedContributionsCount"], "#e0af68"))
    rows.sort(key=lambda x: -x[1])
    open(f"{OUT}/active-projects.svg", "w").write(
        bars(rows, "Where my work went (12 months)", lambda v: f"{v} contributions"))

    # 5. Contributions by weekday (includes private work)
    names = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
    week = [0] * 7
    for d in days:
        week[d["weekday"]] += d["contributionCount"]
    top = max(week) or 1
    body = [f'<line x1="40" y1="190" x2="440" y2="190" stroke="{MUTED}" stroke-width="1"/>']
    for i, v in enumerate(week):
        bh = 115 * v / top
        x = 52 + i * 55
        body.append(f'<rect x="{x}" y="{190 - bh:.1f}" width="34" height="{bh:.1f}" rx="3" fill="{ACCENT}"/>'
                    f'<text x="{x + 17}" y="{184 - bh:.1f}" fill="{MUTED}" font-size="11" text-anchor="middle">{v}</text>'
                    f'<text x="{x + 17}" y="207" fill="{TEXT}" font-size="12" text-anchor="middle">{names[i]}</text>')
    open(f"{OUT}/weekday.svg", "w").write(card("Contributions by weekday (12 months)", "".join(body), 225))

    print(f"Wrote cards for {len(repos)} repos ({private} private), {total_contrib} contributions")


if __name__ == "__main__":
    main()
