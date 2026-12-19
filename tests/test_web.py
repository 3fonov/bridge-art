import io
import json
from pathlib import Path
import time
import threading
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from bridge_art.web import create_app, MAX_BODY
from bridge_art.web_pipeline import trusted_base, profiles, generate_variants


def image_bytes(color='white'):
    stream=io.BytesIO();Image.new('RGB',(80,100),color).save(stream,format='PNG');return stream.getvalue()


class WebTests(unittest.TestCase):
    def setUp(self):
        self.app=create_app();self.context=TestClient(self.app);self.client=self.context.__enter__()
    def tearDown(self):
        self.context.__exit__(None,None,None)

    def submit(self, data=None, image=None):
        return self.client.post('/api/jobs',data=data or {},files={'image':('../../danger.png',image or image_bytes(),'image/png')})

    def wait(self,key):
        until=time.monotonic()+180
        while time.monotonic()<until:
            job=self.client.get('/api/jobs/'+key).json()
            if job['status'] in ('done','error'):return job
            time.sleep(.05)
        self.fail('Job timed out')

    def test_reject_invalid_payloads(self):
        for fields in ({'algorithm':'fake'},{'contrast':'nan'},{'brightness':'nan'},{'brightness':2},{'density':2},{'line_limit':900},
                       {'crop_x':0},{'crop_x':0,'crop_y':0,'crop_size':200}):
            self.assertEqual(self.submit(fields).status_code,422)
        self.assertEqual(self.submit(image=b'not a photo').status_code,422)
        response=self.client.post('/api/jobs',content=b'abc',headers={'content-length':str(MAX_BODY+1)})
        self.assertEqual(response.status_code,413)
        self.assertEqual(self.client.get('/api/config',headers={'origin':'https://evil.example'}).status_code,403)
        self.assertEqual(self.client.get('/api/config',headers={'host':'evil.example'}).status_code,400)

    def test_white_image_reports_error_and_deletes_source(self):
        response=self.submit();self.assertEqual(response.status_code,202)
        job=self.wait(response.json()['id'])
        self.assertEqual(job['status'],'error')
        self.assertIn('слишком светлое',job['error'])
        self.assertFalse((self.app.state.root/job['id']/'source.png').exists())
        self.assertEqual(self.client.get('/api/jobs/'+job['id']+'/print.gcode').status_code,404)

    def test_public_host_requires_configuration_and_same_origin(self):
        site = 'https://bridge-art.trifonov.studio'
        self.assertEqual(self.client.get(site+'/api/config').status_code,400)
        with patch.dict('os.environ',{'BRIDGE_ART_ALLOWED_HOSTS':'bridge-art.trifonov.studio'}):
            app = create_app()
        with TestClient(app,base_url=site) as client:
            self.assertTrue(client.get('/api/config').json()['base_ready'])
            response = client.post('/api/jobs',headers={'origin':site},
                                   files={'image':('invalid.png',b'not an image','image/png')})
            self.assertEqual(response.status_code,422)
            self.assertEqual(client.get('/api/config',headers={'origin':'https://evil.example'}).status_code,403)
            self.assertEqual(client.get('https://evil.example/api/config').status_code,400)
            self.assertEqual(client.get('http://127.0.0.1/api/config').status_code,200)

    def test_actual_gcode_pipeline(self):
        image=Path('assets/buddha-original.png').read_bytes()
        response=self.submit({'line_limit':100,'crop_x':70,'crop_y':170,'crop_size':245},image)
        self.assertEqual(response.status_code,202,response.text)
        job=self.wait(response.json()['id'])
        self.assertEqual(job['status'],'done',job)
        self.assertGreater(job['result']['strands'],0)
        report=self.client.get(job['files']['report']).json()
        plan=self.client.get(job['files']['plan']).json()
        code=self.client.get(job['files']['gcode']).text
        self.assertEqual(report['gcode_ring_center_mm'],[128,126])
        self.assertEqual(report['base_gcode_sha256'],profiles()['x1c']['sha256'])
        self.assertEqual(report['top_cover_mm'],1)
        self.assertEqual(report['start_flow_ratio'],1.4)
        self.assertGreater(report['clearance_z_mm'],report['max_print_z_mm'])
        self.assertEqual(code.count('; STRAND '),len(plan['edges']))
        self.assertEqual(len(plan['edges']),sum(plan['layer_counts']))
        self.assertIn('; TOP_COVER_END',code)
        self.assertIn('M104 S0',code)
        self.assertEqual(self.client.get('/api/jobs/'+job['id']+'/source.png').status_code,404)
        self.assertTrue(self.client.get(job['files']['preview']).content.startswith(b'\x89PNG'))

    def test_all_printer_profiles_and_advanced_settings(self):
        from bridge_art.gcode import split_base
        from bridge_art.geometry import Settings
        image=Path('assets/buddha-original.png').read_bytes()
        for printer,profile in profiles().items():
            with self.subTest(printer=printer):
                fields=dict(line_limit=100,printer=printer,bridge_speed=30,bridge_temperature=215,retract=.6)
                response=self.submit(fields,image)
                self.assertEqual(response.status_code,202,response.text)
                job=self.wait(response.json()['id'])
                self.assertEqual(job['status'],'done',job)
                report=self.client.get(job['files']['report']).json()
                plan=self.client.get(job['files']['plan']).json()
                code=self.client.get(job['files']['gcode']).text
                self.assertEqual(plan['printer'],profile['label'])
                self.assertTrue(plan['settings']['hanger'])
                self.assertEqual(report['settings']['speed'],30)
                self.assertEqual(report['gcode_ring_center_mm'],[128,126])
                self.assertIn('M109 S215',code)
                self.assertIn('; LOCAL_START flow=1.400 speed_ratio=0.800',code)
                self.assertEqual(report['base_gcode_sha256'],profile['sha256'])
                # Prefix contains the complete already-sliced eyelet and its hole.
                # Compare all preserved commands, including distinct machine startup.
                prefix,_,_,_=split_base(trusted_base(printer),Settings(hanger=True,height=1.5,temperature=215))
                import re
                expected='\n'.join(line for line in prefix if not re.match(r'\s*M73(?:\s|$)',line))
                self.assertTrue(code.startswith(expected))
                self.assertGreater(report['clearance_z_mm'],report['max_print_z_mm'])
                self.assertEqual(len(plan['edges']),code.count('; STRAND '))
                preview=Image.open(io.BytesIO(self.client.get(job['files']['preview']).content))
                self.assertEqual(preview.size,(960,960))
                # Hole centre at (0,+77.5mm), mapped through the expanded canvas.
                self.assertEqual(preview.getpixel((480,51)),(255,255,255))
                self.assertEqual(preview.getpixel((480,28)),(16,44,71))

    def test_exif_orientation_crop_bounds(self):
        stream=io.BytesIO()
        image=Image.new('RGB',(100,60),'white');exif=image.getexif();exif[274]=6
        image.save(stream,format='JPEG',exif=exif)
        # Oriented width is 60, so a 70-pixel crop must be rejected.
        self.assertEqual(self.submit({'crop_x':0,'crop_y':0,'crop_size':70},stream.getvalue()).status_code,422)
        response=self.submit({'crop_x':0,'crop_y':20,'crop_size':60},stream.getvalue())
        self.assertEqual(response.status_code,202,response.text)
        self.wait(response.json()['id'])

    def test_variants_then_multiscale_selection(self):
        image = Path('assets/buddha-original.png').read_bytes()
        with patch('bridge_art.web_pipeline.combine_image', side_effect=AssertionError('Gallery must not generate printer commands')):
            response = self.client.post('/api/variants', files={'image':('portrait.png', image, 'image/png')},
                                       data={'crop_x':70,'crop_y':170,'crop_size':245})
            self.assertEqual(response.status_code,202,response.text)
            job = self.wait(response.json()['id'])
        self.assertEqual(job['status'],'done',job)
        variants = job['result']['variants']
        self.assertEqual(len(variants),25)
        self.assertEqual({v['algorithm'] for v in variants},{'features','tonal','multiscale'})
        self.assertEqual(len({(v['algorithm'],v['brightness'],v['contrast'],v['density']) for v in variants}),25)
        thumbs = [self.client.get(v['preview']).content for v in variants]
        self.assertTrue(all(v.startswith(b'\x89PNG') for v in thumbs))
        self.assertEqual(len(set(thumbs)),25)
        for thumbnail, variant in zip(thumbs, variants):
            rendered = Image.open(io.BytesIO(thumbnail))
            self.assertEqual(rendered.mode,'RGB')
            self.assertEqual(rendered.size,(960,960))
            self.assertEqual(rendered.getpixel((0,0)),(255,255,255))
            self.assertGreater(variant['draft_strands'],0)
            self.assertLessEqual(variant['draft_strands'],variant['line_limit'])
            self.assertEqual(variant['line_limit'],800)
        self.assertFalse((self.app.state.root/job['id']/'source.png').exists())
        self.assertEqual(self.client.get('/api/jobs/'+job['id']+'/print.gcode').status_code,404)
        self.assertEqual(self.client.post('/api/jobs/'+job['id']+'/exports').status_code,409)
        chosen = variants[22]
        fields = {key:chosen[key] for key in ('algorithm','brightness','contrast','density','line_limit')}
        fields.update(crop_x=70,crop_y=170,crop_size=245)
        selected = self.wait(self.submit(fields,image).json()['id'])
        self.assertEqual(selected['status'],'done',selected)
        plan = self.client.get(selected['files']['plan']).json()
        self.assertEqual(plan['variant'],'multiscale')
        self.assertEqual(plan['preprocessing']['brightness'],chosen['brightness'])
        self.assertEqual(plan['preprocessing']['crop'],[70,170,315,415])
        self.assertEqual(len(plan['edges']), chosen['draft_strands'])
        self.assertEqual(self.client.get(chosen['preview']).content,
                         self.client.get(selected['files']['preview']).content)

    def test_first_variant_is_available_before_gallery_finishes(self):
        published, release = threading.Event(), threading.Event()
        def controlled(image, out, params, progress, on_variant):
            def publish(variant):
                on_variant(variant)
                if variant['id'] == 0:
                    published.set()
                    if not release.wait(10): raise RuntimeError('Test did not release gallery')
            return generate_variants(image, out, params, progress, publish)
        image = Path('assets/buddha-original.png').read_bytes()
        with patch('bridge_art.web.generate_variants', side_effect=controlled):
            try:
                response = self.client.post('/api/variants', files={'image':('portrait.png',image,'image/png')})
                self.assertEqual(response.status_code,202,response.text)
                self.assertTrue(published.wait(15))
                key = response.json()['id']
                partial = self.client.get('/api/jobs/'+key).json()
                self.assertEqual(partial['status'],'running')
                self.assertEqual(len(partial['result']['variants']),1)
                self.assertEqual(self.client.get(partial['result']['variants'][0]['preview']).status_code,200)
                for name in ('variant-01.png','source.png','print.gcode'):
                    self.assertEqual(self.client.get('/api/jobs/'+key+'/'+name).status_code,404)
            finally:
                release.set()
            complete = self.wait(key)
        self.assertEqual(complete['status'],'done',complete)
        self.assertEqual(len(complete['result']['variants']),25)

    def test_export_preserves_chords_and_uses_selected_machine(self):
        image = Path('assets/buddha-original.png').read_bytes()
        original = self.wait(self.submit({'line_limit':100},image).json()['id'])
        self.assertEqual(original['status'],'done',original)
        plan = self.client.get(original['files']['plan']).json()
        for printer in profiles():
            with self.subTest(printer=printer), patch('algorithms.features.solve', side_effect=AssertionError('Export must not solve again')):
                response = self.client.post('/api/jobs/'+original['id']+'/exports',
                    data=dict(printer=printer,bridge_speed=31,bridge_temperature=212,retract=.65))
                self.assertEqual(response.status_code,202,response.text)
                exported = self.wait(response.json()['id'])
                self.assertEqual(exported['status'],'done',exported)
                new_plan = self.client.get(exported['files']['plan']).json()
                report = self.client.get(exported['files']['report']).json()
                code = self.client.get(exported['files']['gcode']).text
                self.assertEqual(new_plan['edges'],plan['edges'])
                self.assertEqual(new_plan['pins'],plan['pins'])
                self.assertEqual(report['base_gcode_sha256'],profiles()[printer]['sha256'])
                self.assertEqual(report['settings']['speed'],31)
                self.assertEqual(report['settings']['retract'],.65)
                self.assertIn('M109 S212',code)
                self.assertEqual(code.count('; STRAND '),len(plan['edges']))
        self.assertEqual(self.client.post('/api/jobs/'+original['id']+'/exports',data={'printer':'fake'}).status_code,422)

    def test_completed_jobs_are_evicted(self):
        with patch('bridge_art.web.MAX_JOBS',1):
            first=self.submit();self.wait(first.json()['id'])
            second=self.submit()
            self.assertEqual(second.status_code,202,second.text)
            self.assertEqual(self.client.get('/api/jobs/'+first.json()['id']).status_code,404)
            self.wait(second.json()['id'])

    def test_queue_bound_and_unknown_job(self):
        with patch('bridge_art.web.MAX_JOBS',0):
            self.assertEqual(self.submit().status_code,429)
        self.assertEqual(self.client.get('/api/jobs/missing').status_code,404)
        self.assertTrue(self.client.get('/api/config').json()['base_ready'])


if __name__=='__main__':unittest.main()
