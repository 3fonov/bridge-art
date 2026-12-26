"""Read-only website: photographs, chord fitting and G-code stay in the browser."""
import argparse
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .printing import profiles, trusted_base

ROOT = Path(__file__).parent
RUNTIME_FILES = {'__init__.py', 'geometry.py', 'gcode.py', 'image_gcode.py',
                 'layers.py', 'printing.py', 'browser_export.py'}


class SiteOrigin:
    def __init__(self, app, allowed_hosts):
        self.app, self.allowed_hosts = app, allowed_hosts

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        headers = dict(scope.get('headers', []))
        host = headers.get(b'host', b'').decode()
        if host.split(':')[0].lower() not in self.allowed_hosts:
            return await JSONResponse({'detail': 'Недопустимый адрес сайта.'}, 400)(scope, receive, send)
        origin = headers.get(b'origin', b'').decode()
        if origin and origin not in ('http://' + host, 'https://' + host):
            return await JSONResponse({'detail': 'Запрос с другого сайта запрещён.'}, 403)(scope, receive, send)
        return await self.app(scope, receive, send)


def create_app():
    app = FastAPI(title='Bridge Art')
    allowed_hosts = {'localhost', '127.0.0.1', 'testserver'}
    allowed_hosts.update(host.strip().lower() for host in os.environ.get('BRIDGE_ART_ALLOWED_HOSTS', '').split(',') if host.strip())
    app.add_middleware(SiteOrigin, allowed_hosts=allowed_hosts)

    @app.get('/api/config')
    def config():
        try:
            for printer in profiles():
                trusted_base(printer)
            ready = True
        except (OSError, ValueError):
            ready = False
        # Browser streams are decoded, regardless of HTTP compression.
        assets = ROOT / 'static' / 'vendor' / 'pyodide'
        sizes = {'runtime': sum((assets / name).stat().st_size for name in
                                ('pyodide.asm.wasm', 'python_stdlib.zip'))}
        if ready:
            for profile in profiles().values():
                name = profile['filename']
                sizes[name] = (ROOT / 'data' / name).stat().st_size
        return dict(base_ready=ready, export_sizes=sizes, max_upload_bytes=10*1024*1024, max_pixels=20_000_000,
                    computation='browser', printers=profiles())

    @app.get('/runtime/{filename}')
    def runtime(filename: str):
        if filename not in RUNTIME_FILES:
            raise HTTPException(404)
        return FileResponse(ROOT / filename, media_type='text/plain')

    @app.get('/data/{filename}')
    def data(filename: str):
        allowed = {'profiles.json', 'hanger-outline.json'} | {p['filename'] for p in profiles().values()}
        if filename not in allowed:
            raise HTTPException(404)
        return FileResponse(ROOT / 'data' / filename)

    app.mount('/', StaticFiles(directory=ROOT / 'static', html=True), name='static')
    return app


def main():
    import uvicorn
    parser = argparse.ArgumentParser(description='Local Bridge Art website')
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    uvicorn.run(create_app(), host='127.0.0.1', port=args.port)


if __name__ == '__main__':
    main()
