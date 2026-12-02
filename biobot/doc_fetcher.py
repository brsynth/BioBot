"""
Autonomous documentation fetcher for BioBot RAG pipeline.

When no local documentation is found for a programmable biology instrument, this module:
1. Asks the LLM for official documentation URLs (GitHub, ReadTheDocs, manufacturer sites)
2. Fetches content from those URLs (HTML pages, raw text files, PDFs)
3. Saves them permanently to data/docs/{handler}/ for future use

This makes the RAG pipeline self-provisioning — it only fetches once,
then the docs are local for all subsequent runs.
"""

from api_budget import shared_setup
import os, sys
from model_settings import model_for
import re
import time
import json
import requests
import fcntl
import shutil
from contextlib import contextmanager
from urllib.parse import urlparse, urljoin
from openai import OpenAI
from api_budget import metered_openai
OpenAI = metered_openai(OpenAI)
from bs4 import BeautifulSoup
from documentation_text import clean_document_text, is_html, html_document


# Max pages to crawl per source to avoid runaway fetching
MAX_PAGES_PER_SOURCE = 30
MAX_TOTAL_PAGES = 80
REQUEST_TIMEOUT = 15
CRAWL_DELAY = 0.5  # seconds between requests
REQUEST_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.5',
}


def get_openai_client(api_key):
    return OpenAI(api_key=api_key)

def _log(msg):
    """Log to stderr so it doesn't pollute stdout (which engine.py reads as code output)."""
    print(msg, file=sys.stderr, flush=True)


def discover_doc_urls(handler_name, handler_keywords, api_key):
    """
    Use the LLM with web search to find REAL official documentation URLs
    for a programmable biology instrument. Strongly prefers scrapable sources.
    Returns a list of {"url": ..., "type": "page"|"repo"|"docs_site", "description": ...}
    """
    client = get_openai_client(api_key)

    response = client.responses.create(
        model=model_for("documentation"),
        tools=[{"type": "web_search"}],
        input=[
            {
                "role": "system",
                "content": """You are an expert in lab automation documentation.
You have access to web search. Use it to find REAL, VERIFIED official documentation for the given programmable biology platform.

PRIORITY ORDER for sources:
1. **GitHub repositories** — Look for official SDKs, Python libraries, or API wrappers on GitHub. Link to the raw README.md, docs/ folder, or specific .py/.rst/.md files using raw.githubusercontent.com URLs when possible.
2. **ReadTheDocs / GitBook / hosted docs** — Official API documentation sites
3. include OFFICIAL sources from the manufacturer or their official GitHub organization
4. **PDF documentation** — Direct links to .pdf user guides, programming manuals, or API references from the manufacturer's site
5. **PyPI package pages** — Link to the PyPI page if there's an official Python package
6. **Raw text files** — Any .rst, .md, or .txt documentation files accessible via direct URL

Return txt raw file if you find contents that are NOT scrapable

After searching, return ONLY a JSON array of objects with:
- "url": the exact URL (must be from your actual search results)
- "type": "docs_site", "repo", or "page"
- "description": everything that you found

Return 3-10 sources."""
            },
            {
                "role": "user",
                "content": f"Search the web for documentation,references, SDKs, Python libraries, and API references for: {handler_name} (programmable biology instrument). Keywords: {', '.join(handler_keywords)}. Focus on finding GitHub repos, ReadTheDocs sites, and downloadable PDF manuals."
            }
        ]
    )

    raw = response.output_text.strip()
    # Clean potential markdown wrapping
    raw = re.sub(r'^```(?:json)?\s*', '', raw)
    raw = re.sub(r'\s*```$', '', raw)

    try:
        sources = json.loads(raw)
        if isinstance(sources, list):
            _log(f"Discovered documentation sources for: {handler_name}")
            for i, src in enumerate(sources, 1):
                _log(f"  [{i}] {src.get('type', '?').upper()}: {src.get('url', 'N/A')}")
                _log(f"      {src.get('description', 'No description')}")
            return sources
    except json.JSONDecodeError:
        _log(f"WARNING: Could not parse LLM response as JSON: {raw[:200]}")

    return []


MIN_CONTENT_LENGTH = 200  # Skip pages with less than this many characters of text


def _valid_pdf(content, url):
    """Reject error pages and broken PDFs before they enter the shared store."""
    try:
        if not isinstance(content, bytes) or b"%PDF-" not in content[:1024]:
            raise ValueError("missing PDF header")
        import fitz
        with fitz.open(stream=content, filetype="pdf") as document:
            if document.page_count == 0 or document.needs_pass:
                raise ValueError("PDF has no pages or requires a password")
            for page in document:
                page.get_text()
        return True
    except Exception as error:
        _log(f"  Skipping invalid PDF from {url}: {error}")
        return False


def fetch_page_content(url, timeout=REQUEST_TIMEOUT):
    """
    Fetch a URL and extract clean text content.
    Returns (text_content, linked_urls, content_type) or (None, [], "error") on failure.
    """
    try:
        resp = requests.get(url, headers=REQUEST_HEADERS, timeout=timeout, allow_redirects=True)
        resp.raise_for_status()

        content_type = resp.headers.get("Content-Type", "")

        # PDF — save as binary
        if "pdf" in content_type.lower() or urlparse(url).path.lower().endswith(".pdf"):
            if _valid_pdf(resp.content, url):
                return resp.content, [], "pdf"
            return None, [], "error"

        # Prefer actual UTF-8 bytes over requests' default Latin-1 for text/html.
        try:
            text = resp.content.decode('utf-8-sig') if isinstance(resp.content, bytes) else resp.text
        except UnicodeDecodeError:
            text = resp.text
        html = "html" in content_type.lower() or is_html(text)

        # Plain text files (.rst, .txt, .md, .py)
        if not html and any(urlparse(url).path.lower().endswith(ext) for ext in [".rst", ".txt", ".md", ".py"]):
            text = clean_document_text(text)
            if len(text.strip()) >= MIN_CONTENT_LENGTH:
                return text, [], "text"
            return None, [], "error"

        # GitHub raw content
        if not html and urlparse(url).hostname == "raw.githubusercontent.com":
            text = clean_document_text(text)
            if len(text.strip()) >= MIN_CONTENT_LENGTH:
                return text, [], "text"
            return None, [], "error"

        # HTML — parse and extract text + links
        if html or not content_type:
            soup = BeautifulSoup(text, "html.parser")

            # Remove script, style, nav, footer elements
            for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
                tag.decompose()

            # Try to find the main content area
            main = html_document(soup)

            if main:
                text = main.get_text(separator="\n", strip=True)
            else:
                text = soup.get_text(separator="\n", strip=True)

            # Clean up excessive whitespace
            text = clean_document_text(text)

            # Skip pages with too little content (likely JS-rendered or nav-only)
            if len(text.strip()) < MIN_CONTENT_LENGTH:
                return None, [], "error"

            # Extract links for crawling
            links = []
            for a in main.find_all("a", href=True):
                href = a["href"]
                full_url = urljoin(url, href)
                links.append(full_url)

            return text, links, "html"

        return None, [], "unknown"

    except Exception as e:
        _log(f"  Failed to fetch {url}: {e}")
        return None, [], "error"


def is_doc_url(url, base_domain, start_url=None):
    """Check if a URL is likely a documentation page worth crawling."""
    parsed = urlparse(url)

    # Stay on the same domain
    if parsed.scheme not in {'http', 'https'} or parsed.netloc.casefold() != base_domain.casefold():
        return False
    if parsed.hostname in {'github.com', 'raw.githubusercontent.com'}:
        parts = parsed.path.strip('/').split('/')
        if len(parts) < 2:
            return False  # User/organization profiles are not documentation.
        if start_url:
            origin = urlparse(start_url).path.strip('/').split('/')
            if parts[:2] != origin[:2]:
                return False

    # Skip non-doc paths
    skip_patterns = [
        r'/issues', r'/pulls?(/|$)', r'/discussions?(/|$)', r'/commit/', r'/releases',
        r'/(tree|blob)/[0-9a-f]{7,40}(/|$)', r'/commits?/', r'/blame/', r'/compare/',  # past snapshots of a repository
        r'/stargazers', r'/watchers', r'/forks?(/|$)',
        r'(?i)\.(dxf|dwg|step|stp|stl|igs|iges|sldprt|sldasm|f3d|png|jpe?g|gif|svg|ico|bmp|tiff?|mp4|mov|avi|zip|7z|rar|tar|gz|whl|exe|dmg|msi|bin|hex)$',  # CAD, media, archives, binaries
        r'/actions', r'/security', r'/graphs', r'/network',
        r'\.zip$', r'\.tar\.gz$', r'\.whl$',
        r'/login', r'/signup', r'/search',
        r'#', r'\?q=',
    ]
    for pattern in skip_patterns:
        if re.search(pattern, url):
            return False

    # Prefer doc-like paths
    doc_patterns = [
        r'/docs?/', r'/api/', r'/guide/', r'/tutorial/',
        r'/reference/', r'/manual/', r'/getting.?started',
        r'readthedocs', r'\.rst$', r'\.md$', r'\.txt$',
        r'/modules/', r'/commands/', r'/protocol/',
    ]
    for pattern in doc_patterns:
        if re.search(pattern, url, re.I):
            return True

    return True  # Default to allowing if same domain


def crawl_docs_site(start_url, max_pages=MAX_PAGES_PER_SOURCE):
    """
    Crawl a documentation site starting from a URL.
    Returns a list of {"url": ..., "content": ..., "type": ...} dicts.
    """
    parsed = urlparse(start_url)
    base_domain = parsed.netloc
    if not is_doc_url(start_url, base_domain, start_url):
        return []
    visited = set()
    to_visit = [start_url]
    results = []

    while to_visit and len(results) < max_pages:
        url = to_visit.pop(0)

        # Normalize URL
        url = url.split("#")[0]  # Remove fragments
        if url in visited:
            continue
        visited.add(url)

        content, links, content_type = fetch_page_content(url)

        if content and content_type in ("html", "text"):
            # Skip very short pages (navs, redirects)
            if isinstance(content, str) and len(content.strip()) > 100:
                results.append({
                    "url": url,
                    "content": content,
                    "type": content_type
                })
                _log(f"  Fetched: {url} ({len(content)} chars)")
        elif content and content_type == "pdf":
            results.append({
                "url": url,
                "content": content,
                "type": "pdf"
            })
            _log(f"  Fetched PDF: {url}")

        # Add discovered links to crawl queue
        for link in links:
            if link not in visited and is_doc_url(link, base_domain, start_url):
                to_visit.append(link)

        time.sleep(CRAWL_DELAY)

    return results


# ---- Shared documentation store -------------------------------------------------------------
# One copy per address in docs/_shared/files, listed in docs/_shared/index.json. Each device folder holds hard
# links to the files it uses, so updating a shared file updates it for every device, and the loader is unchanged.

def _shared_dir(docs_path):
    shared = os.path.join(os.path.dirname(os.path.abspath(docs_path)), "_shared")
    os.makedirs(os.path.join(shared, "files"), exist_ok=True)
    return shared


@contextmanager
def _shared_entries(docs_path):
    """The shared index, locked across processes, saved on exit."""
    shared = _shared_dir(docs_path)
    path = os.path.join(shared, "index.json")
    with open(os.path.join(shared, "index.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            entries = json.load(open(path))
        except (OSError, ValueError):
            entries = {}
        yield shared, entries
        with open(path + ".tmp", "w") as f:
            json.dump(entries, f, indent=1)
        os.replace(path + ".tmp", path)


def _device_filename(url, content_type, index=0):
    parsed = urlparse(url)
    part = parsed.path.strip("/").replace("/", "_") or parsed.netloc.replace(".", "_") or f"page_{index}"
    if content_type == "pdf":
        return part if part.endswith(".pdf") else f"{part}.pdf"
    return part if part.endswith((".rst", ".md", ".txt")) else f"{part}.txt"


def _link(source, target):
    """Make target a hard link to source (a copy where links are not possible)."""
    if os.path.exists(target) and os.path.samefile(source, target):
        return
    temporary = target + ".link"
    try:
        os.link(source, temporary)
    except OSError:
        shutil.copyfile(source, temporary)
    os.replace(temporary, target)


def mark_crawled(docs_path, url):
    """Record that this site was crawled from this address, so its stored pages can stand for a new crawl."""
    with _shared_entries(docs_path) as (shared, entries):
        entries["_crawled"] = sorted(set(entries.get("_crawled", [])) | {url})


def shared_pages(docs_path, url):
    """Pages already in the shared store for this address: the page itself, or every page of a site that was
    crawled from exactly this address. Other sites are crawled normally (a partial crawl may lack pages)."""
    prefix = url.rstrip("/") + "/"
    with _shared_entries(docs_path) as (shared, entries):
        crawled = url in entries.get("_crawled", [])
        found = [(u, e) for u, e in entries.items() if u != "_crawled" and (u == url or (crawled and u.startswith(prefix)))]
    pages = []
    for u, entry in found:
        path = os.path.join(shared, "files", entry["file"])
        try:
            content = open(path, "rb").read() if entry["type"] == "pdf" else open(path, encoding="utf-8").read()
        except OSError:
            continue
        pages.append({"url": u, "content": clean_document_text(content) if isinstance(content, str) else content, "type": entry["type"]})
    return pages


def save_fetched_docs(docs_path, fetched_pages):
    """Store fetched pages once in the shared store and link them into the device's folder.
    Returns the number of files saved."""
    import hashlib
    os.makedirs(docs_path, exist_ok=True)
    saved = 0
    with _shared_entries(docs_path) as (shared, entries):
        for i, page in enumerate(fetched_pages):
            url, content, content_type = page["url"], page["content"], page["type"]
            if content_type not in ("pdf", "html", "text") or not content:
                continue
            if content_type == "pdf" and not _valid_pdf(content, url):
                continue
            if isinstance(content, str):
                content = clean_document_text(content)
                page = {**page, "content": content}
            name = _device_filename(url, content_type, i)
            key = hashlib.sha256(url.encode()).hexdigest()[:20] + os.path.splitext(name)[1]
            path = os.path.join(shared, "files", key)
            try:
                # Existing public pages are linked, without rewriting their shared bytes.
                if entries.get(url, {}).get('fingerprint') == _fingerprint(page) and os.path.exists(path):
                    with open(path, 'rb') as cached:
                        unchanged = hashlib.sha256(cached.read()).hexdigest() == _fingerprint(page)
                    if unchanged:
                        _link(path, os.path.join(docs_path, name))
                        saved += 1
                        continue
                # Written in place, so every device linked to this file sees the new content.
                if content_type == "pdf":
                    with open(path, "wb") as f:
                        f.write(content)
                else:
                    with open(path, "w", encoding="utf-8") as f:
                        f.write(content)
                entries[url] = {"file": key, "type": content_type, "fingerprint": _fingerprint(page)}
                _link(path, os.path.join(docs_path, name))
                saved += 1
                _log(f"  [{content_type.upper()}] {name} from: {url}")
            except OSError as error:
                _log(f"  Could not save {name}: {error}")
    return saved


def recover_pdf(docs_path, filepath):
    """Retry a damaged PDF from its recorded URL, at most once per five minutes.

    The per-file lock also prevents preload and generation downloading it twice.
    Unknown or ambiguous sources are never guessed from a flattened filename.
    """
    filename = os.path.basename(filepath)
    try:
        with open(os.path.join(docs_path, "sources.json")) as file:
            urls = list(json.load(file))
    except (OSError, ValueError):
        urls = []
    if not urls:
        index = os.path.join(os.path.dirname(os.path.abspath(docs_path)), "_shared", "index.json")
        try:
            with open(index) as file:
                urls = [url for url in json.load(file) if url != "_crawled"]
        except (OSError, ValueError):
            urls = []
    matches = [url for url in urls if _device_filename(url, "pdf") == filename]
    if len(matches) != 1:
        return False
    url = matches[0]
    try:
        with open(str(filepath) + ".repair.lock", "a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            # Another request may have repaired the hard-linked copy meanwhile.
            with open(filepath, "rb") as file:
                if _valid_pdf(file.read(), url):
                    return True
            lock.seek(0)
            previous = lock.read().strip()
            if previous and time.time() - float(previous) < 300:
                return False
            lock.seek(0)
            lock.truncate()
            lock.write(str(time.time()))
            lock.flush()
            _log(f"  Re-downloading damaged PDF: {url}")
            content, _, kind = fetch_page_content(url)
            if not content or kind != "pdf":
                return False
            page = {"url": url, "content": content, "type": "pdf"}
            if not save_fetched_docs(docs_path, [page]):
                return False
            # Record the actual bytes, even when the server's validators did not change.
            record_sources(docs_path, [page])
            # An existing index may have been built while this PDF was skipped.
            with open(os.path.join(docs_path, ".pdf-recovered"), "w") as marker:
                marker.write(str(time.time()))
            _log(f"  Recovered PDF: {filename}")
            return True
    except (OSError, ValueError) as error:
        _log(f"  Could not recover PDF {filename}: {error}")
        return False


def repair_cached_pdfs(docs_path):
    """Repair local PDFs even if an existing index or unchanged ETag hides them."""
    from pathlib import Path
    repaired = 0
    for path in Path(docs_path).glob("*"):
        if path.is_file() and path.suffix.lower() == ".pdf":
            try:
                if not _valid_pdf(path.read_bytes(), str(path)):
                    repaired += bool(recover_pdf(docs_path, str(path)))
            except OSError as error:
                _log(f"  Could not check PDF {path}: {error}")
    return repaired


def migrate_to_shared(docs_path):
    """Once per device: move its tracked files (sources.json) into the shared store; duplicates of a file another
    device already shares become links to that copy. Untracked files are left as they are."""
    marker = os.path.join(docs_path, ".shared")
    if os.path.exists(marker):
        return
    import hashlib
    try:
        known = json.load(open(os.path.join(docs_path, "sources.json")))
    except (OSError, ValueError):
        known = {}
    with _shared_entries(docs_path) as (shared, entries):
        for url in known:
            for content_type in ("pdf", "text"):
                local = os.path.join(docs_path, _device_filename(url, content_type))
                if not os.path.isfile(local) or os.stat(local).st_nlink > 1:
                    continue
                entry = entries.get(url)
                if entry and os.path.isfile(os.path.join(shared, "files", entry["file"])):
                    _link(os.path.join(shared, "files", entry["file"]), local)   # already shared: keep one copy
                else:
                    key = hashlib.sha256(url.encode()).hexdigest()[:20] + os.path.splitext(local)[1]
                    os.replace(local, os.path.join(shared, "files", key))
                    entries[url] = {"file": key, "type": "pdf" if content_type == "pdf" else "text",
                                    "fingerprint": known[url].get("fingerprint")}
                    _link(os.path.join(shared, "files", key), local)
                break
    open(marker, "w").close()
    _log(f"Documentation in {docs_path} moved to the shared store")


def verify_url(url, timeout=10):
    """Use download headers; a rejected HEAD does not mean GET is unavailable."""
    try:
        response = requests.head(url, headers=REQUEST_HEADERS, timeout=timeout, allow_redirects=True)
        try:
            if 200 <= response.status_code < 300:
                return True
        finally:
            response.close()
    except requests.RequestException:
        pass
    try:
        # Stream only the response headers here, not the entire PDF twice.
        response = requests.get(url, headers=REQUEST_HEADERS, timeout=timeout, allow_redirects=True, stream=True)
        try:
            return 200 <= response.status_code < 300
        finally:
            response.close()
    except requests.RequestException:
        return False


def search_github_repos(handler_name, handler_keywords):
    """
    Search GitHub for official repos/docs related to the handler.
    Uses the GitHub search API (no auth needed for public repos).
    Returns a list of source dicts.
    """
    sources = []
    search_terms = [handler_name] + handler_keywords[:2]

    for term in search_terms:
        try:
            query = f"{term} programmable biology instrument"
            resp = requests.get(
                "https://api.github.com/search/repositories",
                params={"q": query, "sort": "stars", "per_page": 3},
                headers={"Accept": "application/vnd.github.v3+json"},
                timeout=10
            )
            if resp.status_code == 200:
                for repo in resp.json().get("items", []):
                    full_name = repo["full_name"]
                    # Try common doc paths
                    for doc_path in ["docs", "api", "documentation", "wiki"]:
                        doc_url = f"https://github.com/{full_name}/tree/main/{doc_path}"
                        raw_url = f"https://github.com/{full_name}/tree/main/{doc_path}"
                        sources.append({
                            "url": raw_url,
                            "type": "repo",
                            "description": f"GitHub: {full_name}/{doc_path}"
                        })
                    # Also add the README
                    sources.append({
                        "url": f"https://raw.githubusercontent.com/{full_name}/main/README.md",
                        "type": "page",
                        "description": f"GitHub README: {full_name}"
                    })
        except Exception as e:
            _log(f"  GitHub search failed for '{term}': {e}")

    return sources


def gather_documentation(handler_name, handler_keywords, api_key, docs_path=None):
    """Find and fetch a device's documentation online. Returns (pages, urls that failed)."""
    all_fetched = []
    failed_urls = []

    # --- Strategy 1: LLM-suggested URLs ---
    _log(f"Searching official documentation sources in the web...")
    sources = discover_doc_urls(handler_name, handler_keywords, api_key)

    if sources:
        _log(f"Found {len(sources)} sources — verifying accessibility...")

        # Filter to only accessible URLs
        verified_sources = []
        for source in sources:
            url = source.get("url", "")
            if not url or not is_doc_url(url, urlparse(url).netloc):
                continue
            reused = shared_pages(docs_path, url) if docs_path else []
            if reused:
                all_fetched.extend(reused)
                _log(f"Reusing {len(reused)} shared pages for {url}")
                continue
            if verify_url(url):
                verified_sources.append(source)
                _log(f"  ✓ Accessible: {url}")
            else:
                failed_urls.append(url)
                _log(f"  ✗ Not accessible: {url}")

        if verified_sources:
            _log(f"Fetching from {len(verified_sources)} accessible sources...")
            time.sleep(2)
            for source in verified_sources:
                url = source.get("url", "")
                source_type = source.get("type", "page")
                desc = source.get("description", "")

                reused = shared_pages(docs_path, url) if docs_path else []
                if reused:  # already in the shared store (e.g. found for another device)
                    _log(f"Reusing {len(reused)} shared pages for {url}")
                    all_fetched.extend(reused)
                    continue
                _log(f"Fetching from {urlparse(url).netloc}: {desc}...")
                time.sleep(2)

                if source_type in ("docs_site", "repo"):
                    pages = crawl_docs_site(url, max_pages=MAX_PAGES_PER_SOURCE)
                    all_fetched.extend(pages)
                    if pages and docs_path:
                        mark_crawled(docs_path, url)
                else:
                    content, _, content_type = fetch_page_content(url)
                    if content:
                        all_fetched.append({
                            "url": url,
                            "content": content,
                            "type": content_type
                        })

                if len(all_fetched) >= MAX_TOTAL_PAGES:
                    break

    # --- Strategy 2: GitHub search fallback ---
    if not all_fetched:
        _log(f"LLM sources unavailable — searching GitHub...")
        time.sleep(2)
        github_sources = search_github_repos(handler_name, handler_keywords)

        for source in github_sources:
            url = source.get("url", "")
            if not url or url in failed_urls or not is_doc_url(url, urlparse(url).netloc):
                continue
            reused = shared_pages(docs_path, url) if docs_path else []
            if reused:
                all_fetched.extend(reused)
                continue

            content, _, content_type = fetch_page_content(url)
            if content:
                all_fetched.append({
                    "url": url,
                    "content": content,
                    "type": content_type
                })
                _log(f"  Fetched from GitHub: {url}")

            if len(all_fetched) >= MAX_TOTAL_PAGES:
                break

    return all_fetched, failed_urls



def reuse_documentation(docs_path, sources):
    """Link already downloaded public sources without another search, crawl or validation request."""
    pages = {}
    for source in sources:
        url = source.get('url') if isinstance(source, dict) else source
        if not isinstance(url, str) or not is_doc_url(url, urlparse(url).netloc):
            continue
        for page in shared_pages(docs_path, url):
            if is_doc_url(page['url'], urlparse(page['url']).netloc):
                pages[page['url']] = page
    if not pages:
        return False
    saved = save_fetched_docs(docs_path, list(pages.values()))
    if saved:
        record_sources(docs_path, list(pages.values()), check_updates=False)
        _log(f"Reused {saved} existing documentation files for {os.path.basename(docs_path)}")
    return bool(saved)


def _fingerprint(page):
    import hashlib
    content = page["content"]
    return hashlib.sha256(content if isinstance(content, bytes) else str(content).encode()).hexdigest()


def _validators(url):
    """The server's cheap change markers for a resource (ETag, Last-Modified), without downloading it."""
    try:
        resp = requests.head(url, timeout=REQUEST_TIMEOUT, allow_redirects=True, headers=REQUEST_HEADERS)
        return {"etag": resp.headers.get("ETag"), "last_modified": resp.headers.get("Last-Modified")} if resp.ok else {}
    except requests.RequestException:
        return {}


def record_sources(docs_path, pages, check_updates=True):
    """Remember each fetched source's fingerprint and change markers, so later checks stay cheap."""
    path = os.path.join(docs_path, "sources.json")
    try:
        known = json.load(open(path))
    except (OSError, ValueError):
        known = {}
    for page in pages:
        known[page["url"]] = {"fingerprint": _fingerprint(page), "fetched": time.strftime("%Y-%m-%d %H:%M:%S"), **(_validators(page["url"]) if check_updates else {})}
    with open(path, "w") as f:
        json.dump(known, f, indent=1)


@shared_setup()
def update_documentation(handler_name, handler_keywords, docs_path, api_key):
    """Keep a device's documentation current. Returns how many documents were new or changed.
    1. For each stored resource, a fast check (server change markers); download only if it may have changed,
       and keep it only if its content really differs.
    2. Search online for resources the database does not have yet, and fetch only those."""
    migrate_to_shared(docs_path)
    repaired = repair_cached_pdfs(docs_path)
    try:
        known = json.load(open(os.path.join(docs_path, "sources.json")))
    except (OSError, ValueError):
        known = {}
    changed = []
    for url, info in known.items():
        now = _validators(url)
        if any(info.get(key) and now.get(key) == info[key] for key in ("etag", "last_modified")):
            continue  # unchanged: nothing downloaded
        content, _, kind = fetch_page_content(url)
        if content and _fingerprint({"content": content}) != info.get("fingerprint"):
            changed.append({"url": url, "content": content, "type": kind})
    for source in discover_doc_urls(handler_name, handler_keywords, api_key) or []:
        url = source.get("url", "")
        if not url or url in known or not is_doc_url(url, urlparse(url).netloc):
            continue
        reused = shared_pages(docs_path, url)
        if reused:  # another device already has it: link, no download
            changed.extend(page for page in reused if page["url"] not in known)
            continue
        if not verify_url(url):
            continue
        if source.get("type") in ("docs_site", "repo"):
            pages = crawl_docs_site(url, max_pages=MAX_PAGES_PER_SOURCE)
            if pages:
                mark_crawled(docs_path, url)
        else:
            content, _, kind = fetch_page_content(url)
            pages = [{"url": url, "content": content, "type": kind}] if content else []
        changed.extend(page for page in pages if page["url"] not in known)
    if changed:
        save_fetched_docs(docs_path, changed)
        record_sources(docs_path, changed)
    _log(f"Documentation check for {handler_name}: {len(known)} stored, {len(changed)} new or changed")
    return len(changed) + repaired


@shared_setup()
def fetch_documentation(handler_name, handler_keywords, docs_path, api_key):
    """
    Main entry point: discover, fetch, and save documentation for a handler.
    Uses a multi-strategy approach:
    1. Try LLM-suggested URLs (verify accessibility first)
    2. Fall back to GitHub API search
    3. If still nothing, report what was attempted
    Returns True if docs were successfully fetched and saved.
    """
    print("STEP:Checking available resources...", flush=True)
    time.sleep(2)

    all_fetched, failed_urls = gather_documentation(handler_name, handler_keywords, api_key, docs_path)

    # --- No docs found at all ---
    if not all_fetched:
        print(f"STEP:Could not fetch documentation for {handler_name}", flush=True)
        if failed_urls:
            _log(f"  Attempted URLs that were not accessible:")
            for url in failed_urls:
                _log(f"    - {url}")
        print(f"STEP:You can manually add documentation files to {docs_path}/", flush=True)
        return False

    # --- Save fetched docs ---
    _log(f"Saving {len(all_fetched)} documents to {docs_path}...")
    saved_count = save_fetched_docs(docs_path, all_fetched)
    record_sources(docs_path, all_fetched)

    if saved_count == 0:
        print(f"STEP:Failed to save any documents", flush=True)
        return False

    _log(f"Successfully saved {saved_count} documentation files for {handler_name}")
    return True
