from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import asyncio, os, sys
sys.path.insert(0, os.path.dirname(__file__))
try:
    from search_engine import init_db, search_index, web_search, ai_answer, crawl_url, index_page, get_stats
except ImportError:
    from backend.search_engine import init_db, search_index, web_search, ai_answer, crawl_url, index_page, get_stats

app = FastAPI(title="NexusSearch", description="Buscador con IA")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

class IndexRequest(BaseModel):
    url: str

@app.on_event("startup")
def startup():
    init_db()
    print("🔍 NexusSearch iniciado")

@app.get("/api/search")
async def search(q: str, lang: str = "es"):
    if not q.strip():
        return {"results": [], "ai_answer": "", "query": q}

    # 1. Buscar en índice local
    local = search_index(q, limit=5)

    # 2. Buscar en la web (DuckDuckGo sin API key)
    web = await web_search(q)

    # Combinar resultados — locales primero, luego web
    seen = set()
    combined = []
    for r in local + web:
        if r["url"] not in seen:
            seen.add(r["url"])
            combined.append(r)

    # 3. Respuesta IA con contexto de los primeros resultados
    context = "\n".join([f"{r['title']}: {r['description']}" for r in combined[:5]])
    answer = await ai_answer(q, context)

    # Indexar resultados web en segundo plano
    asyncio.create_task(index_results_background(web[:3]))

    return {
        "query": q,
        "ai_answer": answer,
        "results": combined[:10],
        "stats": {"total": len(combined), "local": len(local), "web": len(web)}
    }

async def index_results_background(results: list):
    """Indexa páginas web en segundo plano para futuras búsquedas"""
    for r in results:
        if r.get("url", "").startswith("http"):
            data = await crawl_url(r["url"])
            if data:
                index_page(data)

@app.post("/api/index")
async def index_url(req: IndexRequest):
    data = await crawl_url(req.url)
    if not data:
        return {"success": False, "error": "No se pudo indexar la URL"}
    index_page(data)
    return {"success": True, "title": data["title"], "url": req.url}

@app.get("/api/stats")
def stats():
    return get_stats()

# Servir frontend
frontend_path = os.path.join(os.path.dirname(__file__), "..", "frontend")
app.mount("/static", StaticFiles(directory=frontend_path), name="static")

@app.get("/")
def serve():
    return FileResponse(os.path.join(frontend_path, "index.html"))
