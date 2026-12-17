"""Shared preprocessing and honest physical-width comparison for three solvers."""

from dataclasses import asdict
import hashlib
import importlib
import json
import math
from pathlib import Path
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from .geometry import Settings, ring_stl
from .image_gcode import validate_chords

VARIANTS = (("tonal","Тональный"),("features","Контуры лица"),("multiscale","Несколько масштабов"))


def prepare_target(image, crop=None, silhouette=None):
    source = ImageOps.exif_transpose(Image.open(image)).convert("RGB")
    if crop is None:
        width,height = source.size
        side = min(width,height)
        crop = ((width-side)//2,(height-side)//2,(width+side)//2,(height+side)//2)
    square = source.crop(crop)
    if square.width != square.height:
        raise ValueError("Crop must be square")
    mask = Image.new("L",source.size,255 if silhouette is None else 0)
    if silhouette:
        ImageDraw.Draw(mask).polygon(silhouette,fill=255)
    mask = mask.crop(crop).resize((192,192),Image.Resampling.LANCZOS)
    gray = square.convert("L").resize((192,192),Image.Resampling.LANCZOS)
    a = np.asarray(gray,dtype=np.float32)/255
    subject = np.asarray(mask)>128
    low,high = np.percentile(a[subject],(2,98))
    a = np.clip((a-low)/max(float(high-low),0.01),0,1)
    a = np.where(subject,a,1)
    yy,xx=np.mgrid[:192,:192]
    a[((xx-95.5)**2+(yy-95.5)**2)>95.5**2]=1
    return square,a.astype(np.float32),{"crop":list(crop),"silhouette_source_coordinates":silhouette,
                                      "percentile_stretch":[2,98],"gray_limits":[float(low),float(high)]}


def render(pins, edges, path, diameter=0.3, hanger=False, background='#f6f4ef'):
    supersample=4
    scale=6*supersample
    size=(1040 if hanger else 960)*supersample
    canvas=Image.new("RGB",(size,size),background)
    draw=ImageDraw.Draw(canvas)
    center=size/2
    if hanger:
        # Actual single top eyelet, same dimensions as the sliced mesh.
        cy=center-77.5*scale
        r=5.5*scale
        draw.ellipse((center-r,cy-r,center+r,cy+r),fill="#102c47")
        # Concave junction fillets, radius2mm. Follow the same rounded union
        # outline as the source mesh using a small polygon sampled offline.
        import json
        outline=json.loads((Path(__file__).with_name("data")/"hanger-outline.json").read_text())
        draw.polygon([(center+x*scale,center-y*scale) for x,y in outline],fill="#102c47")
    outer,inner=450*supersample,420*supersample
    draw.ellipse((center-outer,center-outer,center+outer,center+outer),fill="#102c47")
    draw.ellipse((center-inner,center-inner,center+inner,center+inner),fill="white")
    if hanger:
        r=2.5*scale
        draw.ellipse((center-r,cy-r,center+r,cy+r),fill=background)
    for a,b in edges:
        p,q=pins[a],pins[b]
        draw.line((center+p[0]*inner,center+p[1]*inner,center+q[0]*inner,center+q[1]*inner),fill="#111111",width=max(1,round(diameter*scale)))
    canvas=canvas.resize((960,960),Image.Resampling.LANCZOS)
    canvas.save(path)
    return canvas


def preview_svg(pins, edges, diameter=0.3):
    lines=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="-78 -78 156 156">',
           '<rect x="-78" y="-78" width="156" height="156" fill="white"/>',
           '<circle r="72.5" fill="none" stroke="#102c47" stroke-width="5"/>']
    for a,b in edges:
        x,y=pins[a];u,v=pins[b]
        lines.append(f'<path d="M{x*70:.4f},{y*70:.4f} L{u*70:.4f},{v*70:.4f}" stroke="#111" stroke-width="{diameter}"/>')
    return "\n".join(lines+['</svg>'])


def run_portrait(args):
    out=args.out
    if out.exists() and any(out.iterdir()):
        raise ValueError("Portrait output directory must be empty")
    out.mkdir(parents=True,exist_ok=True)
    silhouette=json.loads(args.silhouette.read_text()) if args.silhouette else None
    crop,target,processing=prepare_target(args.image,args.crop,silhouette)
    crop.save(out/"crop.png")
    Image.fromarray((target*255).astype(np.uint8)).save(out/"target.png")
    s=Settings(height=1.5,temperature=220,retract=0.4)
    ring_stl(out/"ring-1.5mm.stl",s)
    summaries=[]
    target_blur=np.asarray(Image.fromarray((target*255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(2)),dtype=np.float32)/255
    yy,xx=np.mgrid[:192,:192];mask=(xx-95.5)**2+(yy-95.5)**2<94**2
    for module,title in VARIANTS:
        start=time.monotonic()
        result=importlib.import_module(f"algorithms.{module}").solve(target,pin_count=240,line_count=args.lines,seed=0)
        pins,edges=result["pins"],result["edges"]
        validate_chords(pins,edges)
        elapsed=time.monotonic()-start
        folder=out/module;folder.mkdir()
        plan={"schema":2,"printer":"Bambu Lab X1 Carbon","nozzle_mm":0.4,"material":"PLA",
              "variant":module,"settings":asdict(s),"pins":pins,"edges":edges,"batch_size":200,
              "source_sha256":hashlib.sha256(args.image.read_bytes()).hexdigest(),"preprocessing":processing,
              "solver_metrics":result.get("metrics",{}),"solver_seconds":round(elapsed,3)}
        (folder/"plan.json").write_text(json.dumps(plan,indent=2))
        (folder/"preview.svg").write_text(preview_svg(pins,edges))
        physical=render(pins,edges,folder/"preview.png")
        # Compare actual opaque-line raster, not an optimizer's translucent working canvas.
        aperture=physical.crop((60,60,900,900)).convert("L").resize((192,192),Image.Resampling.LANCZOS)
        blurred=np.asarray(aperture.filter(ImageFilter.GaussianBlur(2)),dtype=np.float32)/255
        rmse=float(np.sqrt(np.mean((blurred[mask]-target_blur[mask])**2)))
        length=sum(math.dist(pins[a],pins[b])*70 for a,b in edges)
        black=float(np.mean(np.asarray(aperture)[mask]<128))
        summary={"variant":module,"title":title,"strands":len(edges),"opaque_preview_blurred_rmse":round(rmse,4),
                 "black_fraction":round(black,3),"unsupported_chord_length_m":round(length/1000,2),"solve_seconds":round(elapsed,2)}
        summaries.append(summary)
        (folder/"comparison.json").write_text(json.dumps(summary,indent=2))
        print(json.dumps(summary,ensure_ascii=False))
    (out/"comparison.json").write_text(json.dumps(summaries,indent=2,ensure_ascii=False))
    cards="".join(f'<article><h2>{item["title"]}</h2><a href="{item["variant"]}/preview.svg"><img src="{item["variant"]}/preview.png"></a>'
                  f'<p>{item["strands"]} линий · {item["unsupported_chord_length_m"]} м мостов · RMSE {item["opaque_preview_blurred_rmse"]}</p>'
                  f'<a href="{item["variant"]}/plan.json">План линий</a></article>' for item in summaries)
    page=f'''<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Будда — три варианта мостами</title><style>body{{font:16px/1.6 system-ui;background:#f6f4ef;color:#102c47;margin:32px auto;padding:0 24px;max-width:1500px}}main{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:20px}}img{{width:100%}}article{{border:1px solid #ccc;padding:16px;border-radius:12px}}h1{{line-height:1.15}}a{{color:inherit}}</style>
<h1>Будда: три независимых алгоритма</h1><p>Кольцо Ø150 / Ø140 мм · основание 1,5 мм · PLA · нити Ø0,30 мм · лимит {args.lines} линий.</p>
<p>Общий кроп, вручную заданный силуэт для удаления фона, одинаковая подготовка контраста.
Алгоритмы останавливаются раньше лимита, если новые линии ухудшают модель.</p>
<details><summary>Исходный кроп и подготовленная цель</summary><img style="width:260px" src="crop.png"><img style="width:260px" src="target.png"></details>
<main>{cards}</main><p>Показаны непрозрачные линии физической толщины, без имитации провисания.
RMSE измерен по размытому непрозрачному превью: меньше — ближе к цели, но это не оценка печатаемости.</p>
<p>Печать: наклонные райзеры 0,30 мм; прайм по ободу 12 мм без ретракта перед первой линией;
после каждых ≤200 линий — две закрепляющие окружности. Высота 1,5 мм относится к основанию:
закрепляющие дорожки и следующие партии добавляют высоту.</p></html>'''
    (out/"index.html").write_text(page)
