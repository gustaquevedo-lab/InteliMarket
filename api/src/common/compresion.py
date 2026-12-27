"""Comprime las respuestas de /api (los listados pesan varios MB). Las descargas de instaladores quedan como estan."""

from starlette.middleware.gzip import GZipMiddleware


class ApiGZipMiddleware(GZipMiddleware):
    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and not scope["path"].startswith("/api/"):
            return await self.app(scope, receive, send)
        await super().__call__(scope, receive, send)
