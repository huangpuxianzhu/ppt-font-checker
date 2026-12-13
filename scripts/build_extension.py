"""Generate the full extension workspace from the shared UI, then zip it."""
import json
from pathlib import Path
import shutil
import sys
from zipfile import ZipFile, ZIP_DEFLATED

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from font_checker.constants import MAX_FILE_MB


def main():
    static=ROOT/'font_checker'/'static'
    extension=ROOT/'extension'
    html=(static/'index.html').read_text('utf-8')
    html=html.replace('__MAX_FILE_MB__', str(MAX_FILE_MB))
    html=html.replace('/static/style.css','style.css').replace('/static/app.js','app.js')
    html=html.replace('<script src="app.js" defer>', '<script src="bridge.js" defer></script>\n  <script src="app.js" defer>')
    html=html.replace('__SESSION_TOKEN__','').replace('本地版 0.2','Chrome 版 0.2')
    (extension/'workspace.html').write_text(html,'utf-8')
    for name in ('style.css','app.js'):
        shutil.copy2(static/name,extension/name)
    manifest=json.loads((extension/'manifest.json').read_text('utf-8'))
    output=ROOT/'dist'/f'ppt-font-checker-chrome-{manifest["version"]}.zip'
    output.parent.mkdir(exist_ok=True)
    with ZipFile(output,'w',ZIP_DEFLATED) as archive:
        for path in sorted(extension.iterdir()):
            if path.is_file():archive.write(path, 'extension/'+path.name)
    print(output)


if __name__=='__main__':main()
