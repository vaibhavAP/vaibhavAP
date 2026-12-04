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
    since = (datetime.now(timezone.utc) - timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
    uid = gql("query($l:String!){user(login:$l){id}}", l=LOGIN)["user"]["id"]
    q = """
    query($l:String!, $uid:ID!, $since:GitTimestamp!, $cursor:String) {
      user(login:$l) {
        contributionsCollection {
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
            defaultBranchRef { target { ... on Commit {
              history(first: 100, since: $since, author: {id: $uid}) { nodes { committedDate } }
            } } }
          }
        }
      }
    }"""
    repos, cursor, first = [], None, None
    while True:
        kw = dict(l=LOGIN, uid=uid, since=since)
        if cursor:
            kw["cursor"] = cursor
        data = gql(q, **kw)["user"]
        first = first or data
        repos += data["repositories"]["nodes"]
        page = data["repositories"]["pageInfo"]
        if not page["hasNextPage"]:
            break
        cursor = page["endCursor"]
    return first["contributionsCollection"], [r for r in repos if r["name"].lower() != LOGIN.lower()]


def card(title, body, height, width=467):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" font-family="Segoe UI, Ubuntu, Helvetica, Arial, sans-serif">'
            f'<rect x="0.5" y="0.5" rx="6" width="{width - 1}" height="{height - 1}" fill="{BG}"/>'
            f'<text x="25" y="38" fill="{TITLE}" font-size="19" font-weight="600">{escape(title)}</text>'
            f'{body}</svg>')


def bars(rows, title, unit):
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
    return card(title, "".join(body), max(y + 14, 110))


def main():
    cc, repos = fetch()
    os.makedirs(OUT, exist_ok=True)
    private = sum(r["isPrivate"] for r in repos)
    commits = cc["totalCommitContributions"] + cc["restrictedContributionsCount"]

    # 1. Stats
    items = [("Commits (last 12 months)", commits),
             ("Pull requests", cc["totalPullRequestContributions"]),
             ("Code reviews", cc["totalPullRequestReviewContributions"]),
             ("Issues", cc["totalIssueContributions"]),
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
        bars(rows, "Languages by project", lambda v: f"{v} project{'s' if v != 1 else ''}"))

    # 3. Languages by code size
    size = {}
    for r in repos:
        for e in r["languages"]["edges"]:
            size[e["node"]["name"]] = size.get(e["node"]["name"], 0) + e["size"]
            colors[e["node"]["name"]] = e["node"]["color"]
    total = sum(size.values()) or 1
    rows = sorted(((k, v / total * 100, colors.get(k)) for k, v in size.items()), key=lambda x: -x[1])
    open(f"{OUT}/languages-by-code.svg", "w").write(bars(rows, "Languages by code", lambda v: f"{v:.1f}%"))

    # 4. Most active projects (commits in the last 12 months); private names hidden
    rows = []
    for c in cc["commitContributionsByRepository"]:
        repo = c["repository"]
        label = "Private project" if repo["isPrivate"] else repo["name"]
        lang = repo["primaryLanguage"] or {}
        rows.append((label, c["contributions"]["totalCount"], lang.get("color")))
    rows.sort(key=lambda x: -x[1])
    open(f"{OUT}/active-projects.svg", "w").write(
        bars(rows, "Most active projects (12 months)", lambda v: f"{v} commits"))

    # 5. Productive time (IST)
    hours = [0] * 24
    for r in repos:
        target = (r.get("defaultBranchRef") or {}).get("target") or {}
        for n in (target.get("history") or {}).get("nodes", []):
            t = datetime.strptime(n["committedDate"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            hours[t.astimezone(IST).hour] += 1
    top = max(hours) or 1
    body = [f'<line x1="40" y1="190" x2="440" y2="190" stroke="{MUTED}" stroke-width="1"/>']
    for h, v in enumerate(hours):
        bh = 120 * v / top
        body.append(f'<rect x="{42 + h * 16.5:.1f}" y="{190 - bh:.1f}" width="12" height="{bh:.1f}" rx="2" fill="{ACCENT}"/>')
        if h % 3 == 0:
            body.append(f'<text x="{48 + h * 16.5:.1f}" y="206" fill="{MUTED}" font-size="11" text-anchor="middle">{h}</text>')
    body.append(f'<text x="440" y="222" fill="{MUTED}" font-size="11" text-anchor="end">hour of day (IST)</text>')
    open(f"{OUT}/productive-time.svg", "w").write(card("Commits by hour (12 months)", "".join(body), 235))

    print(f"Wrote cards for {len(repos)} repos ({private} private), {commits} commits")


if __name__ == "__main__":
    main()
