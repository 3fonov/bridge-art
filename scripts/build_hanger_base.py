"""Rebuild the one-eyelet source mesh. Needs Shapely >=2.1 (development only)."""
from pathlib import Path
import math, struct, zipfile
import xml.etree.ElementTree as ET
from shapely.geometry import Point
from shapely import constrained_delaunay_triangles
from shapely.geometry.polygon import orient


def mesh():
    # Closing radius 2 mm rounds the two concave ring/eyelet junctions.
    outer = Point(0, 0).buffer(75, quad_segs=180).union(Point(0, 77.5).buffer(5.5, quad_segs=64))
    outer = outer.buffer(2, quad_segs=32).buffer(-2, quad_segs=32)
    poly = orient(outer.difference(Point(0,0).buffer(70,quad_segs=180)).difference(Point(0,77.5).buffer(2.5,quad_segs=64)))
    triangles=[]
    for t in constrained_delaunay_triangles(poly).geoms:
        p=list(orient(t).exterior.coords)[:3]
        triangles.extend([tuple((x,y,1.5) for x,y in p),tuple((x,y,0) for x,y in reversed(p))])
    for ring in [poly.exterior,*poly.interiors]:
        for a,b in zip(ring.coords,list(ring.coords)[1:]):
            a0=(*a,0); b0=(*b,0); a1=(*a,1.5); b1=(*b,1.5)
            triangles.extend([(a0,b0,b1),(a0,b1,a1)])
    return poly,triangles


def build():
    poly,triangles=mesh();out=Path('assets/slicing');out.mkdir(exist_ok=True)
    with (out/'ring-hanger.stl').open('wb') as f:
        f.write(b'Bridge Art 150/140 H1.5 eyelet hole5 outer11 fillet2'.ljust(80,b'\0'));f.write(struct.pack('<I',len(triangles)))
        for a,b,c in triangles:
            u=[b[i]-a[i] for i in range(3)];v=[c[i]-a[i] for i in range(3)]
            n=[u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]];length=math.sqrt(sum(x*x for x in n))
            f.write(struct.pack('<12fH',*(x/length for x in n),*a,*b,*c,0))
    import shutil
    shutil.copyfile(out/'ring-hanger.stl',Path('bridge_art/data/ring-hanger.stl'))
    ns='http://schemas.microsoft.com/3dmanufacturing/core/2015/02'
    model=ET.Element('model',unit='millimeter',xmlns=ns);res=ET.SubElement(model,'resources');obj=ET.SubElement(res,'object',id='1',type='model');m=ET.SubElement(obj,'mesh');vs=ET.SubElement(m,'vertices');ts=ET.SubElement(m,'triangles')
    vertices={}
    for tri in triangles:
        ids=[]
        for p in tri:
            if p not in vertices:
                vertices[p]=len(vertices);ET.SubElement(vs,'vertex',x=str(p[0]),y=str(p[1]),z=str(p[2]))
            ids.append(vertices[p])
        ET.SubElement(ts,'triangle',v1=str(ids[0]),v2=str(ids[1]),v3=str(ids[2]))
    b=ET.SubElement(model,'build');ET.SubElement(b,'item',objectid='1',transform='1 0 0 0 1 0 0 0 1 128 128 0')
    with zipfile.ZipFile(out/'ring-hanger.3mf','w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('3D/3dmodel.model',ET.tostring(model,encoding='utf-8',xml_declaration=True))
        z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    import json
    Path('bridge_art/data/hanger-outline.json').write_text(json.dumps(list(poly.exterior.coords)))
    print('Bounds',poly.bounds,'holes',len(poly.interiors),'triangles',len(triangles))

if __name__=='__main__':build()
