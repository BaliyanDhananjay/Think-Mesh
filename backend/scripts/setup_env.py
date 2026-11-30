import os
import secrets
import socket
from pathlib import Path

from dotenv import set_key


def available_port(preferred: int) -> int:
    for candidate in range(preferred, preferred + 100):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            try:
                listener.bind(("127.0.0.1", candidate))
            except OSError:
                continue
            return candidate
    raise RuntimeError(f"No free local port found near {preferred}.")


def create_local_env(target: Path) -> bool:
    if target.exists():
        return False
    database_password = secrets.token_urlsafe(32)
    redis_password = secrets.token_urlsafe(32)
    database_port = available_port(5432)
    redis_port = available_port(6379)
    backend_port = available_port(8000)
    frontend_port = available_port(5173)
    values = {
        "ENVIRONMENT": "development",
        "LOG_LEVEL": "INFO",
        "POSTGRES_DB": "thinkmesh",
        "POSTGRES_USER": "thinkmesh",
        "POSTGRES_PASSWORD": database_password,
        "REDIS_PASSWORD": redis_password,
        "POSTGRES_PORT": str(database_port),
        "REDIS_PORT": str(redis_port),
        "DATABASE_URL": (
            f"postgresql+psycopg://thinkmesh:{database_password}@localhost:{database_port}/thinkmesh"
        ),
        "REDIS_URL": f"redis://:{redis_password}@localhost:{redis_port}/0",
        "BACKEND_PORT": str(backend_port),
        "FRONTEND_PORT": str(frontend_port),
        "FRONTEND_URL": f"http://localhost:{frontend_port}",
        "BACKEND_URL": f"http://localhost:{backend_port}",
        "VITE_API_BASE_URL": "/api/v1",
        "LLM_PROVIDER": "",
        "LLM_API_KEY": "",
        "LLM_MODEL": "",
        "EMBEDDING_MODEL": "",
        "TAVILY_API_KEY": "",
        "JWT_SECRET": secrets.token_urlsafe(48),
    }
    descriptor = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)
    for name, value in values.items():
        set_key(target, name, value, quote_mode="never")
    return True


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    created = create_local_env(root / ".env")
    print("Created local .env with generated secrets." if created else "Existing .env preserved.")
