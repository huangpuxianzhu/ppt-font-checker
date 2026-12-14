"""Acceptance check for a frozen bridge, without registering a browser or AI client."""
import argparse
import asyncio
from io import BytesIO
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
from urllib.parse import urlencode, unquote
from urllib.request import Request, urlopen

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from font_checker import __version__
from font_checker.constants import EXTENSION_ORIGIN
from font_checker.engine import Deck
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

RULES={'zh':'Microsoft YaHei','ja':'Meiryo','ko':'Malgun Gothic','en':'Arial'}


def native(bridge,environment,message):
    raw=json.dumps(message).encode()
    result=subprocess.run([str(bridge),EXTENSION_ORIGIN+'/'],input=struct.pack('=I',len(raw))+raw,capture_output=True,env=environment,timeout=35)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace'))
    length=struct.unpack('=I',result.stdout[:4])[0]
    payload=json.loads(result.stdout[4:4+length])
    if not payload.get('ok'):
        raise RuntimeError(payload)
    return payload


async def verify_mcp(bridge,environment,sample):
    params=StdioServerParameters(command=str(bridge),args=['--mcp'],env=environment)
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as client:
            await client.initialize()
            listing=await client.list_tools()
            assert len(listing.tools)==7
            def payload(result):
                assert not result.isError,result.content
                return result.structuredContent or json.loads(result.content[0].text)
            numbers=payload(await client.call_tool('inspect_page_numbers',{'input_path':str(sample)}))
            assert numbers['slides'] == numbers['present'] + numbers['missing'] + numbers['review'] > 0
            using_defaults=payload(await client.call_tool('inspect_fonts',{'input_path':str(sample)}))
            assert using_defaults['rules']=={**RULES,'zh':'Personal Sans'}
            print('Frozen MCP: shared custom font defaults and last-used fallback passed.')
            task=payload(await client.call_tool('inspect_fonts',{'input_path':str(sample),'fonts':RULES}))['task_id']
            fixed=payload(await client.call_tool('fix_all_fonts',{'task_id':task}))
            exported=payload(await client.call_tool('export_font_pptx',{'task_id':task}))
            assert exported['verification']['verified']
            assert Deck(Path(exported['output_path']).read_bytes()).report(RULES)['summary']['mismatch']==0
            print('Frozen MCP: 7 tools discovered, inspection/fix/export/reopen passed.')


def main():
    parser=argparse.ArgumentParser();parser.add_argument('bridge');args=parser.parse_args()
    bridge=Path(args.bridge).resolve();sample=ROOT/'examples'/'四语言字体测试.pptx'
    with TemporaryDirectory(prefix='font-checker-bundle-test-') as folder:
        env={**os.environ,'PPT_FONT_CHECKER_HOME':folder,'PYINSTALLER_RESET_ENVIRONMENT':'1'}
        eof=subprocess.run([str(bridge),'--mcp'],input=b'',capture_output=True,env=env,timeout=15)
        assert eof.returncode==0 and b'Traceback' not in eof.stderr,eof.stderr
        assert native(bridge,env,{'type':'ping'})['version']==__version__
        try:
            connection=native(bridge,env,{'type':'connect'})
        except Exception:
            log = Path(folder) / "service.log"
            if log.is_file():
                print(log.read_bytes()[-3000:].decode("utf-8", errors="replace"), file=sys.stderr)
            raise
        try:
            second=native(bridge,env,{'type':'connect'})
            assert connection['base']==second['base']
            headers={'X-Session-Token':connection['token'],'Origin':EXTENSION_ORIGIN}
            probe = Request(connection['base'] + '/api/mcp/test', headers=headers, method='POST')
            with urlopen(probe, timeout=25) as response:
                assert len(json.load(response)['tools']) == 7
            settings={lang:{'options':[], 'default':''} for lang in RULES}
            settings['zh']={'options':['Personal Sans'], 'default':'Personal Sans'}
            fonts_url=connection['base']+'/api/fonts'
            json.load(urlopen(Request(fonts_url,data=json.dumps(settings).encode(),headers={**headers,'Content-Type':'application/json'})))
            assert json.load(urlopen(Request(fonts_url,headers=headers)))['fonts']==settings
            query=urlencode({'filename':sample.name,'rules':json.dumps(RULES),'primary':'zh'})
            request=Request(connection['base']+'/api/open?'+query,data=sample.read_bytes(),headers={**headers,'Content-Type':'application/octet-stream'})
            with urlopen(request) as response:
                assert response.headers['Access-Control-Allow-Origin']==EXTENSION_ORIGIN
                report=json.load(response)
            number=next(r for r in report['rows'] if r['text']=='120')
            assert number['expected']==RULES['zh']
            session=report['session_id']
            request=Request(connection['base']+'/api/sessions/'+session+'/actions',data=b'{"operation":"apply_all"}',headers={**headers,'Content-Type':'application/json'})
            json.load(urlopen(request))
            request=Request(connection['base']+'/api/sessions/'+session+'/export',method='POST',headers=headers)
            with urlopen(request) as response:
                check=json.loads(unquote(response.headers['X-Verification']));output=response.read()
            assert check['verified'] and Deck(output).report(RULES)['summary']['mismatch']==0
            config=native(bridge,env,{'type':'mcp_config'})['config']
            assert Path(config['mcpServers']['ppt-font-checker']['command']).samefile(bridge)
            print('Frozen Chrome protocol: handshake, service reuse, extension-origin upload, body-font numbers, repair and export passed.')
            asyncio.run(verify_mcp(bridge,env,sample))
        finally:
            urlopen(Request(connection['base']+'/api/shutdown',method='POST',headers={'X-Session-Token':connection['token']})).read()
            # The Windows service briefly holds its log open after responding.
            for _ in range(100):
                if not (Path(folder) / "connection.json").exists():
                    try:
                        (Path(folder) / "service.log").unlink(missing_ok=True)
                        break
                    except PermissionError:
                        pass
                time.sleep(0.1)


if __name__=='__main__':main()
