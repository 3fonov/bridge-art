"""Переслайсить встроенные профили из сохранённых настроек, без изменения пресетов пользователя."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('printers', nargs='+', help='Ключи из profiles.json, например a1-mini mk4s')
    parser.add_argument('--slicer', default='/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer')
    args = parser.parse_args()
    registry_path = ROOT/'bridge_art/data/profiles.json'
    registry = json.loads(registry_path.read_text())
    sources = ROOT/'assets/slicing'
    # Проверить все ключи до запуска и записи файлов.
    for key in args.printers:
        if key not in registry or not (sources/f'{key}-process.json').is_file():
            parser.error(f'Нет сохранённого комплекта нового профиля: {key}')
    for key in args.printers:
        profile = registry[key]
        with tempfile.TemporaryDirectory(prefix=f'bridge-art-{key}-') as folder:
            work = Path(folder)
            with zipfile.ZipFile(sources/'ring-hanger.3mf') as src, zipfile.ZipFile(work/'ring.3mf','w',zipfile.ZIP_DEFLATED) as dst:
                for name in src.namelist():
                    data = src.read(name)
                    if name == '3D/3dmodel.model':
                        original = b'1 0 0 0 1 0 0 0 1 128 128 0'
                        assert original in data, 'Изменилось исходное размещение кольца'
                        data = data.replace(original, f"1 0 0 0 1 0 0 0 1 {profile['center_x']} {profile['center_y']} 0".encode())
                    dst.writestr(name,data)
            output = work/'output'
            output.mkdir()
            subprocess.run([args.slicer,'--datadir',str(work/'datadir'),
                            '--load-settings',f'{sources}/{key}-machine.json;{sources}/{key}-process.json',
                            '--load-filaments',str(sources/f'{key}-filament.json'),
                            '--arrange','0','--orient','0','--slice','0','--outputdir',str(output),str(work/'ring.3mf')],check=True)
            codes = list(output.glob('*.gcode'))
            if len(codes) != 1:
                raise ValueError('Ожидался один G-code основания')
            code = codes[0].read_text()
            if code.count('; BRIDGE_ART_INSERT\n') != 1:
                raise ValueError('Основа не содержит единственный маркер вставки')
            (ROOT/'bridge_art/data'/profile['filename']).write_text(code)
            profile['sha256'] = hashlib.sha256(code.encode()).hexdigest()
            registry_path.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n')
            print(f'{key}: {profile["sha256"]}')


if __name__ == '__main__':
    main()
