"""
Motor de búsqueda con IA — NexusSearch
- Indexa páginas web reales
- Búsqueda full-text con SQLite FTS5
- Respuestas inteligentes con IA (Groq gratis)
"""
import sqlite3, httpx, os, asyncio, re
from datetime import datetime
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup

DB_PATH = os.getenv("DB_PATH", os.path.join(os.path.dirname(__file__), "..", "data", "search.db"))

def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS pages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT UNIQUE,
            title TEXT,
            description TEXT,
            content TEXT,
            domain TEXT,
            score REAL DEFAULT 1.0,
            indexed_at TEXT
        )
    """)
    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS pages_fts USING fts5(
            title, description, content, url,
            content='pages', content_rowid='id'
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS queries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            query TEXT,
            results_count INTEGER,
            created_at TEXT
        )
    """)
    conn.commit()
    conn.close()

def get_conn():
    return sqlite3.connect(DB_PATH)

async def crawl_url(url: str) -> dict | None:
    """Descarga y extrae contenido de una URL"""
    try:
        headers = {"User-Agent": "Mozilla/5.0 (compatible; NexusSearch/1.0)"}
        async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
            resp = await client.get(url, headers=headers)
            if resp.status_code != 200:
                return None
            if "text/html" not in resp.headers.get("content-type", ""):
                return None
        soup = BeautifulSoup(resp.text, "lxml")
        # Extraer título
        title = soup.find("title")
        title = title.get_text(strip=True) if title else url
        # Extraer descripción
        desc = soup.find("meta", attrs={"name": "description"})
        desc = desc.get("content", "") if desc else ""
        if not desc:
            og_desc = soup.find("meta", attrs={"property": "og:description"})
            desc = og_desc.get("content", "") if og_desc else ""
        # Extraer contenido principal
        for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
            tag.decompose()
        content = " ".join(soup.get_text(separator=" ").split())[:5000]
        domain = urlparse(url).netloc
        return {"url": url, "title": title[:200], "description": desc[:500], "content": content, "domain": domain}
    except Exception as e:
        return None

def index_page(data: dict):
    """Guarda una página en el índice"""
    conn = get_conn()
    try:
        conn.execute("""
            INSERT OR REPLACE INTO pages (url, title, description, content, domain, indexed_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (data["url"], data["title"], data["description"], data["content"], data["domain"], datetime.now().isoformat()))
        conn.execute("""
            INSERT OR REPLACE INTO pages_fts (rowid, title, description, content, url)
            SELECT id, title, description, content, url FROM pages WHERE url = ?
        """, (data["url"],))
        conn.commit()
    finally:
        conn.close()

def search_index(query: str, limit: int = 10) -> list:
    """Busca en el índice local"""
    conn = get_conn()
    try:
        # Búsqueda FTS
        results = conn.execute("""
            SELECT p.url, p.title, p.description, p.domain, p.score,
                   rank as relevance
            FROM pages_fts
            JOIN pages p ON pages_fts.rowid = p.id
            WHERE pages_fts MATCH ?
            ORDER BY rank
            LIMIT ?
        """, (query, limit)).fetchall()
        return [{"url": r[0], "title": r[1], "description": r[2], "domain": r[3], "score": r[4]} for r in results]
    except:
        return []
    finally:
        conn.close()

def get_stats() -> dict:
    conn = get_conn()
    try:
        pages = conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0]
        domains = conn.execute("SELECT COUNT(DISTINCT domain) FROM pages").fetchone()[0]
        queries = conn.execute("SELECT COUNT(*) FROM queries").fetchone()[0]
        return {"pages_indexed": pages, "domains": domains, "total_queries": queries}
    finally:
        conn.close()

async def ai_answer(query: str, context: str) -> str:
    """Genera una respuesta inteligente con Groq (gratis)"""
    api_key = os.getenv("GROQ_API_KEY", "")
    if not api_key:
        return ""
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": "llama-3.1-8b-instant",
                    "messages": [
                        {"role": "system", "content": "Eres un asistente de búsqueda inteligente. Responde la pregunta del usuario de forma clara y concisa basándote en el contexto. Máximo 3 oraciones."},
                        {"role": "user", "content": f"Pregunta: {query}\n\nContexto de búsqueda:\n{context[:2000]}"}
                    ],
                    "max_tokens": 300
                }
            )
            return resp.json()["choices"][0]["message"]["content"]
    except:
        return ""

async def web_search(query: str) -> list:
    """Busca en la web usando DuckDuckGo (sin API key)"""
    try:
        url = f"https://html.duckduckgo.com/html/?q={httpx.QueryParams({'q': query})}"
        headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
        async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
            resp = await client.get(f"https://html.duckduckgo.com/html/", params={"q": query}, headers=headers)
        soup = BeautifulSoup(resp.text, "lxml")
        results = []
        for result in soup.select(".result")[:8]:
            title_el = result.select_one(".result__title")
            snippet_el = result.select_one(".result__snippet")
            url_el = result.select_one(".result__url")
            if title_el and url_el:
                title = title_el.get_text(strip=True)
                snippet = snippet_el.get_text(strip=True) if snippet_el else ""
                domain = url_el.get_text(strip=True)
                link = title_el.find("a")
                href = link.get("href", "") if link else ""
                # Extraer URL real del redirect de DDG
                if "uddg=" in href:
                    href = httpx.QueryParams(href.split("?")[-1]).get("uddg", href)
                results.append({"url": href, "title": title, "description": snippet, "domain": domain})
        return results
    except Exception as e:
        return []
