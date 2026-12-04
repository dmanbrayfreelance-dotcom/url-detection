"""
Backend environment and application settings with MongoDB Atlas support.
"""
import os
from pydantic import ConfigDict
from pydantic_settings import BaseSettings
from typing import List, Optional

class Settings(BaseSettings):
    model_config = ConfigDict(env_file=".env", extra="ignore", case_sensitive=True)

    PROJECT_NAME: str = "TrackPhish Enhanced API"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"
    
    # CORS
    BACKEND_CORS_ORIGINS: List[str] = [
        "https://url-detection-omega.vercel.app",
        "https://url-detection-4faf.onrender.com",
        "http://localhost:3000",
        "http://localhost:5173",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:5173",
    ]

    # MongoDB Atlas Configuration (must be supplied via environment variables / .env)
    MONGODB_USERNAME: str = os.getenv("MONGODB_USERNAME", "")
    MONGODB_PASSWORD: str = os.getenv("MONGODB_PASSWORD", "")
    MONGODB_URI: str = os.getenv("MONGODB_URI", os.getenv("MONGO_URI", ""))
    MONGODB_DB_NAME: str = os.getenv(
        "MONGODB_DB_NAME",
        os.getenv("MONGO_DB_NAME", "trackphish_enhanced")
    )
    USE_IN_MEMORY_FALLBACK: bool = True

    # ML Inference Default
    DEFAULT_INFERENCE_MODE: str = "teacher_attention"  # or "onnx_student"

settings = Settings()
