# main.py - Backend YouTube Transcription API
"""
API para extrair transcrições do YouTube
Deploy: Railway.app (grátis)

Funcionalidades:
- Extração de legendas do YouTube
- Cache inteligente (7 dias)
- Rate limiting
- CORS habilitado
- Fallback de idiomas
"""

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import TranscriptsDisabled, NoTranscriptFound, VideoUnavailable
import re
from datetime import datetime, timedelta
from collections import defaultdict
import time

app = FastAPI(
    title="YouTube Transcription API",
    description="API para extrair transcrições de vídeos do YouTube",
    version="1.0.0"
)

# ==========================================
# CORS - Permite chamadas do seu frontend
# ==========================================
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Em produção, especifique seu domínio Dyad
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ==========================================
# CACHE EM MEMÓRIA
# ==========================================
cache = {}
CACHE_DURATION = timedelta(days=7)

# ==========================================
# RATE LIMITING
# ==========================================
request_counts = defaultdict(list)
MAX_REQUESTS_PER_MINUTE = 20
MAX_REQUESTS_PER_HOUR = 200

def check_rate_limit(ip: str):
    """Verifica rate limit por IP"""
    now = time.time()
    
    # Limpar requests antigos (> 1 hora)
    request_counts[ip] = [t for t in request_counts[ip] if now - t < 3600]
    
    # Contar no último minuto
    recent = [t for t in request_counts[ip] if now - t < 60]
    
    if len(recent) >= MAX_REQUESTS_PER_MINUTE:
        return False, f"Rate limit: máximo {MAX_REQUESTS_PER_MINUTE} requisições/minuto"
    
    if len(request_counts[ip]) >= MAX_REQUESTS_PER_HOUR:
        return False, f"Rate limit: máximo {MAX_REQUESTS_PER_HOUR} requisições/hora"
    
    request_counts[ip].append(now)
    return True, None

# ==========================================
# FUNÇÕES DE CACHE
# ==========================================
def get_cache_key(video_id: str) -> str:
    return f"transcript_{video_id}"

def get_from_cache(video_id: str):
    cache_key = get_cache_key(video_id)
    
    if cache_key in cache:
        data, timestamp = cache[cache_key]
        if datetime.now() - timestamp < CACHE_DURATION:
            return data
        else:
            del cache[cache_key]
    
    return None

def save_to_cache(video_id: str, data: dict):
    cache_key = get_cache_key(video_id)
    cache[cache_key] = (data, datetime.now())

# ==========================================
# FUNÇÕES DE TRANSCRIÇÃO
# ==========================================
def extract_video_id(url: str) -> str:
    """Extrai ID de URLs do YouTube"""
    patterns = [
        r'(?:v=|/)([0-9A-Za-z_-]{11}).*',
        r'^([0-9A-Za-z_-]{11})$'
    ]
    
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    
    raise ValueError("URL inválida. Use: youtube.com/watch?v=... ou youtu.be/...")

def fetch_transcript(video_id: str, languages: list = None):
    """
    Busca transcrição com fallback de idiomas
    """
    if languages is None:
        languages = ['pt', 'en', 'es', 'fr', 'de', 'it']
    
    try:
        # Listar todas as transcrições disponíveis
        transcript_list = YouTubeTranscriptApi.list_transcripts(video_id)
        
        # Tentar encontrar no idioma preferido
        transcript = None
        for lang in languages:
            try:
                transcript = transcript_list.find_transcript([lang])
                break
            except:
                continue
        
        # Se não encontrou, pega a primeira disponível
        if not transcript:
            available = list(transcript_list)
            if available:
                transcript = available[0]
            else:
                raise NoTranscriptFound(video_id, languages, None)
        
        # Buscar dados
        data = transcript.fetch()
        
        # Converter para texto
        text = ' '.join([entry['text'] for entry in data])
        
        # Metadados
        word_count = len(text.split())
        char_count = len(text)
        duration_seconds = data[-1]['start'] + data[-1]['duration'] if data else 0
        
        return {
            'success': True,
            'text': text,
            'language': transcript.language,
            'language_code': transcript.language_code,
            'is_generated': transcript.is_generated,
            'is_translatable': transcript.is_translatable,
            'word_count': word_count,
            'char_count': char_count,
            'duration_seconds': int(duration_seconds),
            'duration_formatted': f"{int(duration_seconds // 60)}:{int(duration_seconds % 60):02d}",
            'segments_count': len(data)
        }
        
    except TranscriptsDisabled:
        raise HTTPException(
            status_code=403, 
            detail="Legendas desabilitadas neste vídeo pelo criador"
        )
    except NoTranscriptFound:
        raise HTTPException(
            status_code=404, 
            detail=f"Nenhuma transcrição encontrada. Idiomas tentados: {', '.join(languages)}"
        )
    except VideoUnavailable:
        raise HTTPException(
            status_code=404, 
            detail="Vídeo não disponível (privado, deletado ou com restrição)"
        )
    except Exception as e:
        raise HTTPException(
            status_code=500, 
            detail=f"Erro ao buscar transcrição: {str(e)}"
        )

# ==========================================
# ENDPOINTS
# ==========================================

@app.get("/")
def root():
    """Informações da API"""
    return {
        "name": "YouTube Transcription API",
        "version": "1.0.0",
        "status": "online",
        "endpoints": {
            "GET /": "Informações da API",
            "GET /health": "Health check",
            "GET /transcript/{video_id}": "Buscar transcrição por ID",
            "GET /transcript": "Buscar transcrição por URL",
            "GET /stats": "Estatísticas da API",
            "DELETE /cache/{video_id}": "Limpar cache de um vídeo",
            "DELETE /cache": "Limpar todo o cache"
        },
        "features": [
            "Cache de 7 dias",
            "Rate limiting (20/min, 200/hora)",
            "Suporte a múltiplos idiomas",
            "Fallback automático de idiomas",
            "CORS habilitado"
        ],
        "supported_languages": ["pt", "en", "es", "fr", "de", "it"],
        "cache_size": len(cache),
        "docs": "/docs"
    }

@app.get("/health")
def health():
    """Health check"""
    return {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "cache_entries": len(cache),
        "active_ips": len(request_counts)
    }

@app.get("/transcript/{video_id}")
async def get_transcript_by_id(
    request: Request,
    video_id: str,
    lang: str = "pt,en,es,fr"
):
    """
    Buscar transcrição por ID do vídeo
    
    Args:
        video_id: ID do vídeo (11 caracteres)
        lang: Idiomas preferidos separados por vírgula (ex: pt,en,es)
    
    Returns:
        JSON com transcrição e metadados
    """
    # Rate limiting
    client_ip = request.client.host
    allowed, error_msg = check_rate_limit(client_ip)
    
    if not allowed:
        raise HTTPException(status_code=429, detail=error_msg)
    
    # Validar video_id
    if not re.match(r'^[a-zA-Z0-9_-]{11}$', video_id):
        raise HTTPException(status_code=400, detail="ID de vídeo inválido")
    
    # Verificar cache
    cached = get_from_cache(video_id)
    if cached:
        return {
            **cached,
            "from_cache": True,
            "cached_at": cached.get('cached_at')
        }
    
    # Buscar transcrição
    languages = [l.strip() for l in lang.split(',')]
    result = fetch_transcript(video_id, languages)
    
    # Adicionar metadados
    result['video_id'] = video_id
    result['from_cache'] = False
    result['cached_at'] = datetime.now().isoformat()
    
    # Salvar no cache
    save_to_cache(video_id, result)
    
    return result

@app.get("/transcript")
async def get_transcript_by_url(
    request: Request,
    url: str,
    lang: str = "pt,en,es,fr"
):
    """
    Buscar transcrição por URL do YouTube
    
    Args:
        url: URL completa do YouTube ou ID do vídeo
        lang: Idiomas preferidos separados por vírgula
    
    Returns:
        JSON com transcrição e metadados
    """
    try:
        video_id = extract_video_id(url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    
    return await get_transcript_by_id(request, video_id, lang)

@app.get("/stats")
def get_stats():
    """Estatísticas da API"""
    total_requests = sum(len(v) for v in request_counts.values())
    
    return {
        "cache": {
            "total_entries": len(cache),
            "video_ids": list(cache.keys())
        },
        "requests": {
            "total": total_requests,
            "active_ips": len(request_counts),
            "limits": {
                "per_minute": MAX_REQUESTS_PER_MINUTE,
                "per_hour": MAX_REQUESTS_PER_HOUR
            }
        },
        "uptime": "online"
    }

@app.delete("/cache/{video_id}")
def clear_cache_entry(video_id: str):
    """Limpar cache de um vídeo específico"""
    cache_key = get_cache_key(video_id)
    
    if cache_key in cache:
        del cache[cache_key]
        return {"success": True, "message": f"Cache do vídeo {video_id} limpo"}
    
    return {"success": False, "message": "Vídeo não encontrado no cache"}

@app.delete("/cache")
def clear_all_cache():
    """Limpar todo o cache"""
    cache.clear()
    return {
        "success": True, 
        "message": "Todo o cache foi limpo"
    }

# ==========================================
# STARTUP
# ==========================================
@app.on_event("startup")
async def startup():
    print("=" * 60)
    print("🚀 YouTube Transcription API iniciada!")
    print("=" * 60)
    print(f"📊 Rate limits: {MAX_REQUESTS_PER_MINUTE}/min, {MAX_REQUESTS_PER_HOUR}/hora")
    print(f"🗄️  Cache: {CACHE_DURATION.days} dias de duração")
    print(f"🌐 CORS: Habilitado para todos os domínios")
    print("=" * 60)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)