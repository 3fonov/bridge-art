"""Bounded web interface. Local run: python -m bridge_art.web."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import io
import json
import logging
import math
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
import uuid
import warnings

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps, UnidentifiedImageError
from starlette.formparsers import MultiPartException

from .web_pipeline import generate, generate_variants, export_plan, trusted_base, profiles

MAX_UPLOAD = 10*1024*1024
MAX_BODY = MAX_UPLOAD+64*1024
MAX_PIXELS = 20_000_000
TTL = 3600
MAX_JOBS = 8


class BodyLimit:
    def __init__(self, app, allowed_hosts):
        self.app = app
        self.allowed_hosts = allowed_hosts
    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http': return await self.app(scope,receive,send)
        headers = dict(scope.get('headers',[]))
        host = headers.get(b'host', b'').decode().split(':')[0].lower()
        if host not in self.allowed_hosts:
            return await JSONResponse({'detail':'Недопустимый адрес сайта.'},400)(scope,receive,send)
        origin = headers.get(b'origin',b'').decode()
        if origin and origin not in ('http://'+headers.get(b'host',b'').decode(), 'https://'+headers.get(b'host',b'').decode()):
            return await JSONResponse({'detail':'Запрос с другого сайта запрещён.'},403)(scope,receive,send)
        try: length = int(headers.get(b'content-length',b'0'))
        except ValueError: length = MAX_BODY+1
        if length > MAX_BODY:
            return await JSONResponse({'detail':'Фото должно быть не больше 10 МБ.'},413)(scope,receive,send)
        total = 0
        async def limited():
            nonlocal total
            message = await receive()
            total += len(message.get('body',b''))
            if total > MAX_BODY: raise MultiPartException('Фото должно быть не больше 10 МБ.')
            return message
        return await self.app(scope,limited,send)


def create_app():
    root = Path(tempfile.mkdtemp(prefix='bridge-art-web-'))
    jobs = {}
    lock = threading.RLock()
    executor = ThreadPoolExecutor(max_workers=1,thread_name_prefix='bridge-art')
    @asynccontextmanager
    async def lifespan(app):
        try: yield
        finally:
            executor.shutdown(wait=True,cancel_futures=True)
            shutil.rmtree(root,ignore_errors=True)
    app = FastAPI(title='Bridge Art',lifespan=lifespan)
    allowed_hosts = {'localhost','127.0.0.1','testserver'}
    allowed_hosts.update(host.strip().lower() for host in os.environ.get('BRIDGE_ART_ALLOWED_HOSTS','').split(',') if host.strip())
    app.add_middleware(BodyLimit,allowed_hosts=allowed_hosts)
    app.state.jobs = jobs
    app.state.root = root

    def clean():
        now = time.monotonic()
        for key,item in list(jobs.items()):
            if item['status'] in ('done','error') and now-item.get('_finished',now) > TTL:
                shutil.rmtree(root/key,ignore_errors=True); del jobs[key]

    def worker(key, params):
        folder = root/key
        def progress(stage):
            with lock: jobs[key].update(status='running',stage=stage)
        def variant_ready(variant):
            ready = dict(variant, preview=f'/api/jobs/{key}/variant-{variant["id"]:02}.png')
            with lock:
                previous = (jobs[key].get('result') or {}).get('variants', [])
                jobs[key]['result'] = dict(variants=[*previous, ready])
        try:
            kind = jobs[key].get('kind', 'generate')
            if kind == 'variants':
                result = generate_variants(folder/'source.png', folder, params, progress, variant_ready)
                for variant in result['variants']:
                    variant['preview'] = f'/api/jobs/{key}/variant-{variant["id"]:02}.png'
            elif kind == 'export':
                result = export_plan(folder, json.loads((folder/'plan.json').read_text()), params, progress)
            else:
                result = generate(folder/'source.png',folder,params,progress)
            (folder/'source.png').unlink(missing_ok=True)
            with lock:
                jobs[key].update(_finished=time.monotonic(),status='done',stage='Готово',result=result,
                    files={k:f'/api/jobs/{key}/{v}' for k,v in {'preview':'preview.png','target':'target.png','gcode':'print.gcode','plan':'plan.json','report':'report.json'}.items()})
        except ValueError as exc:
            (folder/'source.png').unlink(missing_ok=True)
            with lock: jobs[key].update(_finished=time.monotonic(),status='error',stage='Расчёт не завершён',error=str(exc))
        except Exception:
            logging.exception('Job failed: %s',key)
            (folder/'source.png').unlink(missing_ok=True)
            with lock: jobs[key].update(_finished=time.monotonic(),status='error',stage='Ошибка расчёта',error='Не удалось завершить расчёт. Попробуйте другое изображение.')

    @app.get('/api/config')
    def config():
        try: trusted_base(); ready=True
        except (OSError,ValueError): ready=False
        return dict(base_ready=ready,max_upload_bytes=MAX_UPLOAD,max_pixels=MAX_PIXELS,
                    algorithms=['features','tonal','multiscale'],printers=profiles(),defaults=dict(algorithm='features',contrast=1,brightness=1,density=.8,line_limit=800,printer='x1c',bridge_speed=25,bridge_temperature=220,retract=.4),retention_seconds=TTL)

    @app.post('/api/variants',status_code=202)
    @app.post('/api/jobs',status_code=202)
    async def submit(request: Request, image: UploadFile=File(...),algorithm: str=Form('features'),
                     contrast: float=Form(1),brightness: float=Form(1),density: float=Form(.8),line_limit: int=Form(800),
                     printer: str=Form('x1c'),bridge_speed: float=Form(25),bridge_temperature: int=Form(220),retract: float=Form(.4),
                     crop_x: int|None=Form(None),crop_y: int|None=Form(None),crop_size: int|None=Form(None)):
        try:
            if algorithm not in ('features','tonal','multiscale') or not math.isfinite(contrast) or not .5<=contrast<=2 or not math.isfinite(brightness) or not .5<=brightness<=1.5 or not math.isfinite(density) or not .3<=density<=1 or not 100<=line_limit<=800:
                raise HTTPException(422,'Некорректные параметры расчёта.')
            if printer not in profiles() or not math.isfinite(bridge_speed) or not 5<=bridge_speed<=80 or not 190<=bridge_temperature<=230 or not math.isfinite(retract) or not 0<=retract<=1.5:
                raise HTTPException(422,'Некорректные настройки принтера или нет готовой основы для выбранной модели.')
            payload = await image.read(MAX_UPLOAD+1)
            if len(payload)>MAX_UPLOAD: raise HTTPException(413,'Фото должно быть не больше 10 МБ.')
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter('error',Image.DecompressionBombWarning)
                    source = Image.open(io.BytesIO(payload))
                    if source.format not in ('PNG','JPEG','WEBP'): raise ValueError()
                    if source.width*source.height>MAX_PIXELS: raise ValueError()
                    source = ImageOps.exif_transpose(source).convert('RGB')
                    source.load()
            except (UnidentifiedImageError,OSError,ValueError,Image.DecompressionBombError,Image.DecompressionBombWarning):
                raise HTTPException(422,'Нужен корректный JPEG, PNG или WebP до 20 мегапикселей.')
            crop=None
            if any(v is not None for v in (crop_x,crop_y,crop_size)):
                if any(v is None for v in (crop_x,crop_y,crop_size)) or crop_size<16 or crop_x<0 or crop_y<0 or crop_x+crop_size>source.width or crop_y+crop_size>source.height:
                    raise HTTPException(422,'Квадрат кадрирования должен находиться внутри фотографии и быть не меньше 16 пикселей.')
                crop=(crop_x,crop_y,crop_x+crop_size,crop_y+crop_size)
            if min(source.size)<16: raise HTTPException(422,'Фото должно быть не меньше 16 × 16 пикселей.')
            try: trusted_base(printer)
            except (OSError,ValueError) as exc: raise HTTPException(503,str(exc))
            with lock:
                clean()
                if len(jobs)>=MAX_JOBS:
                    completed=[(item.get('_finished',time.monotonic()),key) for key,item in jobs.items() if item['status'] in ('done','error') and '_finished' in item]
                    if completed:
                        _,old=min(completed);shutil.rmtree(root/old,ignore_errors=True);del jobs[old]
                    else: raise HTTPException(429,'Очередь заполнена. Дождитесь завершения текущих расчётов.')
                key=uuid.uuid4().hex
                folder=root/key;folder.mkdir()
                source.save(folder/'source.png')
                jobs[key]=dict(id=key,status='queued',stage='В очереди',error=None,result=None,files={},kind='variants' if request.url.path == '/api/variants' else 'generate')
                params=dict(algorithm=algorithm,contrast=contrast,brightness=brightness,density=density,line_limit=line_limit,crop=crop,printer=printer,bridge_speed=bridge_speed,bridge_temperature=bridge_temperature,retract=retract)
                executor.submit(worker,key,params)
                return dict(jobs[key])
        finally: await image.close()

    def get_job(key):
        with lock:
            clean()
            if key not in jobs: raise HTTPException(404,'Результат не найден или срок хранения истёк.')
            return {k:v for k,v in jobs[key].items() if not k.startswith('_')}

    @app.get('/api/jobs/{key}')
    def status(key: str): return get_job(key)

    @app.post('/api/jobs/{key}/exports', status_code=202)
    def export(key: str, printer: str=Form('x1c'),bridge_speed: float=Form(25),
               bridge_temperature: int=Form(220),retract: float=Form(.4)):
        if printer not in profiles() or not math.isfinite(bridge_speed) or not 5<=bridge_speed<=80 or not 190<=bridge_temperature<=230 or not math.isfinite(retract) or not 0<=retract<=1.5:
            raise HTTPException(422,'Проверьте модель принтера, скорость, температуру и ретракт.')
        try: trusted_base(printer)
        except (OSError,ValueError) as exc: raise HTTPException(503,str(exc))
        with lock:
            item = get_job(key)
            if item['status'] != 'done' or item.get('kind') == 'variants':
                raise HTTPException(409,'Сначала выберите вариант и дождитесь расчёта нитей.')
            if MAX_JOBS < 2:
                raise HTTPException(429,'Очередь заполнена. Повторите скачивание позже.')
            if len(jobs) >= MAX_JOBS:
                completed = [(v.get('_finished',time.monotonic()), k) for k,v in jobs.items()
                             if k != key and v['status'] in ('done','error')]
                if not completed: raise HTTPException(429,'Очередь заполнена. Повторите скачивание позже.')
                _, old = min(completed); shutil.rmtree(root/old,ignore_errors=True); del jobs[old]
            new = uuid.uuid4().hex
            folder = root/new; folder.mkdir()
            for filename in ('plan.json','preview.png','target.png'):
                shutil.copyfile(root/key/filename, folder/filename)
            jobs[new] = dict(id=new,status='queued',stage='В очереди',error=None,result=None,files={},kind='export')
            params = dict(printer=printer,bridge_speed=bridge_speed,bridge_temperature=bridge_temperature,retract=retract)
            executor.submit(worker,new,params)
            return dict(jobs[new])

    @app.get('/api/jobs/{key}/{filename}')
    def artifact(key: str,filename: str):
        item=get_job(key)
        allowed = ('preview.png','target.png','print.gcode','plan.json','report.json') if item.get('kind') != 'variants' else tuple(f'variant-{i:02}.png' for i in range(25))
        ready = item['status'] == 'done'
        if item.get('kind') == 'variants':
            ready = any(filename == f'variant-{variant["id"]:02}.png'
                        for variant in (item.get('result') or {}).get('variants', []))
        if filename not in allowed or not ready or not (root/key/filename).is_file():
            raise HTTPException(404,'Файл пока недоступен.')
        return FileResponse(root/key/filename,filename=f'bridge-art-{key[:8]}-{filename}' if not filename.endswith('.png') else None,
                            headers={'Cache-Control':'no-store'})

    static=Path(__file__).with_name('static')
    app.mount('/',StaticFiles(directory=static,html=True,check_dir=False),name='static')
    return app


def main():
    import uvicorn
    parser=argparse.ArgumentParser(description='Local Bridge Art web interface')
    parser.add_argument('--port',type=int,default=8765)
    args=parser.parse_args()
    uvicorn.run(create_app(),host='127.0.0.1',port=args.port)


if __name__=='__main__': main()
