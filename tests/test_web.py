import io
import json
from pathlib import Path
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from bridge_art.web import create_app, MAX_BODY
from bridge_art.web_pipeline import trusted_base, profiles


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
        until=time.monotonic()+60
        while time.monotonic()<until:
            job=self.client.get('/api/jobs/'+key).json()
            if job['status'] in ('done','error'):return job
            time.sleep(.05)
        self.fail('Job timed out')

    def test_reject_invalid_payloads(self):
        for fields in ({'algorithm':'fake'},{'contrast':'nan'},{'density':2},{'line_limit':900},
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
                self.assertEqual(preview.getpixel((480,51)),(246,244,239))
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
