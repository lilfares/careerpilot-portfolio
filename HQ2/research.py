"""Read-only web search. The only external input is the submitted public query."""
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, urlunsplit
import json
import ipaddress
import re
import subprocess

import httpx

ROOT = Path(__file__).resolve().parent
DDGS_HELPER = ROOT / "ddgs_search.py"


def clean(value, limit):
    return " ".join(str(value or "").split())[:limit]


def public_link(raw):
    if not isinstance(raw, str) or len(raw) > 2048 or re.search(r"[\x00-\x20\\\x7f]", raw):
        return None
    try:
        url = urlsplit(raw)
        if url.scheme not in ("http", "https") or not url.hostname or url.username is not None:
            return None
        host = url.hostname.lower().rstrip(".")
        if url.port not in (None, 80, 443):
            return None
        if host.endswith((".localhost", ".local", ".internal", ".lan", ".home")) or "." not in host:
            return None
        try:
            ipaddress.ip_address(host)
            return None
        except ValueError:
            pass
        if re.fullmatch(r"[0-9.]+", host) or not re.fullmatch(r"[a-z0-9.-]+", host):
            return None
        if host in ("duckduckgo.com", "www.duckduckgo.com") and url.path == "/l/":
            target = parse_qs(url.query).get("uddg", [""])[0]
            if "duckduckgo.com/l/" in target.lower():
                return None
            return public_link(target)
        return urlunsplit((url.scheme, host, url.path or "/", url.query, ""))
    except ValueError:
        return None


def normalize(rows, limit, jobs=False):
    seen = set()
    results = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        url = public_link(row.get("href"))
        if not url or url in seen:
            continue
        title = clean(row.get("title"), 250)
        snippet = clean(row.get("body"), 850)
        if not title:
            continue
        if jobs and re.search(r"\b(?:help\s*desk|IT support|technical support|service desk)\b|الدعم الفني",
                              title, flags=re.I):
            continue
        results.append({"title": title, "url": url, "snippet": snippet})
        seen.add(url)
        if len(results) >= limit:
            break
    return results


def ddgs_python():
    # Use the project virtual environment.
    for venv in (ROOT.parent / ".venv",):
        py = venv / "Scripts" / "python.exe"
        if py.is_file() and (venv / "Lib" / "site-packages" / "ddgs").is_dir():
            return py
    return None


def from_ddgs(py, query, limit, timelimit=None):
    process = subprocess.run([str(py), "-I", str(DDGS_HELPER)], cwd=str(ROOT),
                             input=json.dumps({"query": query, "limit": limit, "timelimit": timelimit}).encode("utf-8"),
                             capture_output=True, timeout=12,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if process.returncode:
        raise ValueError("DDGS unavailable")
    rows = json.loads(process.stdout)
    if not isinstance(rows, list):
        raise ValueError("Unexpected search response")
    return rows


class SearchHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items = []
        self.field = None

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if "result__a" in classes:
            link = attrs.get("href", "")
            if link.startswith("//"):
                link = "https:" + link
            elif link.startswith("/l/"):
                link = "https://duckduckgo.com" + link
            self.items.append({"title": "", "body": "", "href": link})
            self.field = "title"
        elif "result__snippet" in classes and self.items:
            self.field = "body"

    def handle_endtag(self, tag):
        if tag == "a":
            self.field = None

    def handle_data(self, data):
        if self.field:
            self.items[-1][self.field] += data


def html_search(query):
    page = SearchHTML()
    with httpx.Client(timeout=8, trust_env=False, follow_redirects=False) as client:
        with client.stream("GET", "https://html.duckduckgo.com/html/", params={"q": query},
                           headers={"User-Agent": "CareerPilot/1.0 (personal search)",
                                    "Accept": "text/html"}) as response:
            response.raise_for_status()
            total = 0
            for chunk in response.iter_text():
                total += len(chunk)
                if total > 2_000_000:
                    break
                page.feed(chunk)
    page.close()
    return page.items


class NoMatches(ValueError):
    """A response without usable links is not proof that a different query will fail."""

def searx(query,limit,jobs,google=False,days=7):
    with httpx.Client(timeout=8,trust_env=False,follow_redirects=False) as client:
        params={'q':query,'format':'json','categories':'general','language':'all'}
        if jobs:params['time_range']='day' if days==1 else 'week' if days<=7 else 'month'
        if google:params['engines']='google'
        r=client.get('http://127.0.0.1:8081/search',params=params)
        r.raise_for_status()
        rows=normalize([{'title':x.get('title'),'href':x.get('url'),'body':x.get('content')} for x in r.json()['results'] if isinstance(x,dict)],limit,jobs)
        if rows:return ('Google via SearXNG' if google else 'SearXNG'),rows
        raise NoMatches('No results from the local search engine.')

def search(query, limit, jobs=False,local=False,google=False,days=7):
    if google:
        try:return searx(query,limit,jobs,True,days)
        except (httpx.HTTPError,ValueError,KeyError,TypeError,OSError):
            raise ValueError('Google via SearXNG unavailable. Check port 8081, JSON and the Google engine.') from None
    if local:
        try:return searx(query,limit,jobs,days=days)
        except (httpx.HTTPError,ValueError,KeyError,TypeError):
            raise ValueError('SearXNG is unavailable at 127.0.0.1:8081. Enable JSON or switch to web search.') from None
    py = ddgs_python()
    if py:
        try:
            rows = normalize(from_ddgs(py, query, min(limit * 2, 30), ('d' if days==1 else 'w' if days<=7 else 'm') if jobs else None), limit, jobs)
            if rows:
                return "DDGS", rows
        except (ValueError, OSError, subprocess.SubprocessError):
            pass
    try:
        rows = normalize(html_search(query), limit, jobs)
    except (httpx.HTTPError, ValueError, OSError):
        raise ValueError("Search unavailable. Check your internet connection and retry later.") from None
    if not rows:
        raise NoMatches("No usable links returned. Try a different query or retry later. The provider may be rate limiting searches.")
    return "DuckDuckGo", rows
