#!/usr/bin/env python3
"""Regenerate the dynamic sections of the profile README from the GitHub API.

Everything between <!--NAME:START--> and <!--NAME:END--> markers is rewritten.
Standard library only, so the workflow needs no dependencies.
"""
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

USER = os.environ.get("GH_USER", "akshyat02")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
README = Path(__file__).resolve().parent.parent / "README.md"
NOW = datetime.now(timezone.utc)


def api(path):
    req = urllib.request.Request(f"https://api.github.com{path}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", "profile-readme-updater")
    if TOKEN:
        req.add_header("Authorization", f"Bearer {TOKEN}")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def ago(iso):
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    s = int((NOW - dt).total_seconds())
    for unit, secs in (("year", 31536000), ("month", 2592000), ("week", 604800),
                       ("day", 86400), ("hour", 3600), ("minute", 60)):
        if s >= secs:
            n = s // secs
            return f"{n} {unit}{'s' if n > 1 else ''} ago"
    return "just now"


def esc(text):
    return (text or "").replace("|", "\\|").replace("\n", " ").strip()


def trim(text, n=90):
    text = esc(text)
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def own_repos(repos):
    return [r for r in repos
            if not r["fork"] and not r["archived"] and r["name"].lower() != USER.lower()]


def section_top(repos):
    def score(r):
        days = (NOW - datetime.fromisoformat(r["pushed_at"].replace("Z", "+00:00"))).days
        freshness = max(0, 365 - days) / 365  # 0..1, favours recently touched repos
        return r["stargazers_count"] * 3 + r["forks_count"] * 2 + freshness * 2

    top = sorted(own_repos(repos), key=score, reverse=True)[:6]
    rows = ["| Repo | What it is | Lang | ⭐ | 🍴 |", "|:--|:--|:--:|:--:|:--:|"]
    for r in top:
        rows.append(
            f"| [**{r['name']}**]({r['html_url']}) | {trim(r['description']) or '—'} "
            f"| `{r['language'] or '—'}` | {r['stargazers_count']} | {r['forks_count']} |"
        )
    return "\n".join(rows)


def section_recent(repos):
    recent = sorted(own_repos(repos), key=lambda r: r["pushed_at"], reverse=True)[:5]
    lines = []
    for r in recent:
        lang = f" · `{r['language']}`" if r["language"] else ""
        desc = f" — {trim(r['description'], 80)}" if r["description"] else ""
        lines.append(f"- [**{r['name']}**]({r['html_url']}){desc}{lang} <sub>· pushed {ago(r['pushed_at'])}</sub>")
    return "\n".join(lines)


def describe(ev):
    t, repo, p = ev["type"], ev["repo"]["name"], ev.get("payload", {})
    link = f"[{repo}](https://github.com/{repo})"
    if t == "PushEvent":
        n = p.get("size") or len(p.get("commits", [])) or 1
        return f"📦 Pushed {n} commit{'s' if n > 1 else ''} to {link}"
    if t == "CreateEvent":
        kind = p.get("ref_type", "repository")
        return f"🌱 Created {kind} {'`' + p['ref'] + '` in ' if p.get('ref') else ''}{link}"
    if t == "PullRequestEvent":
        pr = p.get("pull_request", {})
        action = "Merged" if pr.get("merged") else p.get("action", "updated").capitalize()
        return f"🔀 {action} PR [#{pr.get('number')}]({pr.get('html_url')}) in {link}"
    if t == "IssuesEvent":
        i = p.get("issue", {})
        return f"🐛 {p.get('action', 'updated').capitalize()} issue [#{i.get('number')}]({i.get('html_url')}) in {link}"
    if t == "IssueCommentEvent":
        i = p.get("issue", {})
        return f"💬 Commented on [#{i.get('number')}]({p.get('comment', {}).get('html_url')}) in {link}"
    if t == "WatchEvent":
        return f"⭐ Starred {link}"
    if t == "ForkEvent":
        return f"🍴 Forked {link}"
    if t == "ReleaseEvent":
        rel = p.get("release", {})
        return f"🚀 Released [{rel.get('tag_name')}]({rel.get('html_url')}) of {link}"
    if t == "PublicEvent":
        return f"🎉 Open-sourced {link}"
    return None


def section_activity():
    try:
        events = api(f"/users/{USER}/events/public?per_page=60")
    except Exception as e:  # events API can hiccup; keep the old content then
        print(f"activity: {e}", file=sys.stderr)
        return None
    lines, seen = [], set()
    for ev in events:
        text = describe(ev)
        if not text or text in seen:
            continue
        seen.add(text)
        lines.append(f"{len(lines) + 1}. {text} <sub>· {ago(ev['created_at'])}</sub>")
        if len(lines) == 6:
            break
    return "\n".join(lines) or "_Quiet lately — something is brewing._ ☕"


def section_langs(repos):
    totals = {}
    for r in own_repos(repos):
        try:
            for lang, size in api(f"/repos/{r['full_name']}/languages").items():
                totals[lang] = totals.get(lang, 0) + size
        except Exception as e:
            print(f"langs {r['name']}: {e}", file=sys.stderr)
    total = sum(totals.values()) or 1
    top = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)[:7]
    width = max((len(k) for k, _ in top), default=0)
    out = ["```text"]
    for lang, size in top:
        pct = size / total * 100
        bar = "█" * round(pct / 4) + "░" * (25 - round(pct / 4))
        out.append(f"{lang.ljust(width)}  {bar}  {pct:5.1f}%")
    out.append("```")
    return "\n".join(out)


def section_stats(user, repos):
    mine = own_repos(repos)
    stars = sum(r["stargazers_count"] for r in mine)
    forks = sum(r["forks_count"] for r in mine)
    years = NOW.year - int(user["created_at"][:4])

    def badge(label, value, color, logo):
        return (f'<img src="https://img.shields.io/badge/{label}-{value}-{color}'
                f'?style=flat-square&logo={logo}&logoColor=white" alt="{label}" />')

    return "\n  ".join([
        badge("Stars%20earned", stars, "f5c518", "github"),
        badge("Forks", forks, "8957e5", "git"),
        badge("Public%20repos", user["public_repos"], "2ea043", "github"),
        badge("Followers", user["followers"], "36bcf7", "github"),
        badge("On%20GitHub", f"{years}%2B%20years", "6e7681", "github"),
    ])


def replace(text, name, body):
    if body is None:
        return text
    pattern = re.compile(rf"(<!--{name}:START-->)(.*?)(<!--{name}:END-->)", re.S)
    sep = "" if name == "UPDATED" else "\n"
    return pattern.sub(lambda m: f"{m.group(1)}{sep}{body}{sep}{m.group(3)}", text)


def strip_updated(text):
    return re.sub(r"<!--UPDATED:START-->.*?<!--UPDATED:END-->", "", text, flags=re.S)


def main():
    user = api(f"/users/{USER}")
    repos = api(f"/users/{USER}/repos?per_page=100&type=owner&sort=pushed")

    old = README.read_text(encoding="utf-8")
    new = old
    new = replace(new, "STATS", section_stats(user, repos))
    new = replace(new, "TOP_REPOS", section_top(repos))
    new = replace(new, "RECENT_REPOS", section_recent(repos))
    new = replace(new, "ACTIVITY", section_activity())
    new = replace(new, "LANGS", section_langs(repos))

    # Only bump the timestamp (and thus commit) when real content changed.
    if strip_updated(new) == strip_updated(old) and "UPDATED:START--><!--UPDATED:END" not in old:
        print("No changes.")
        return
    new = replace(new, "UPDATED", f"🤖 Auto-updated {NOW:%d %b %Y, %H:%M} UTC")
    README.write_text(new, encoding="utf-8")
    print("README updated.")


if __name__ == "__main__":
    main()
