import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import platform
from app.config import get_settings
from app.modules.finance.router import router as finance
from app.modules.recruitment.router import router as recruitment
from app.modules.sales.router import router as sales
from app.modules.voice.router import router as voice

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(title="OpsPilot AI", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=[get_settings().web_url], allow_methods=["*"], allow_headers=["*"])
for router in (platform.router, recruitment, sales, voice, finance):
    app.include_router(router)


@app.get("/health")
def health():
    return {"ok": True}
