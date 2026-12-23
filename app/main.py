from fastapi import FastAPI

from app.api import router

app = FastAPI(title="Тьютор по профильной математике ЕГЭ", version="0.1.0")
app.include_router(router)
