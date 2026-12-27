from fastapi import APIRouter

from app.api.v1 import auth, chat, conversations, health, knowledge, memory, profiles, voice

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(chat.router)
api_router.include_router(knowledge.router)
api_router.include_router(memory.router)
api_router.include_router(conversations.router)
api_router.include_router(profiles.router)
api_router.include_router(voice.router)
