"""Captures headless pour vérifier le rendu (repli WebGL 2 : un canvas WebGPU n'est pas capturable en headless).

Usage : npm run build && Q='?gl=1' python3 tools/screenshots.py /tmp/shot B:150 A:144 balade:110
Demande playwright et Chrome (variable CHROME, défaut /usr/bin/google-chrome).
"""
import sys, json, subprocess, time
from playwright.sync_api import sync_playwright
import os
# usage: shot.py out_prefix anim:frame[:free] ...   (size via env)
import os
W=int(os.environ.get('W',720)); Hh=int(os.environ.get('H',720))
srv=subprocess.Popen(['python3','-m','http.server','8123','--directory',os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'dist')],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
time.sleep(0.8)
try:
  with sync_playwright() as p:
    b=p.chromium.launch(executable_path=os.environ.get('CHROME','/usr/bin/google-chrome'), args=['--no-sandbox','--enable-unsafe-webgpu','--enable-features=Vulkan','--use-vulkan=swiftshader','--use-angle=swiftshader','--ignore-gpu-blocklist'])
    pg=b.new_page(viewport={'width':W,'height':Hh})
    logs=[]
    pg.on('console', lambda m: logs.append(m.type+': '+m.text[:1500]))
    pg.on('pageerror', lambda e: logs.append('PAGEERROR: '+str(e)[:1500]))
    pg.goto('http://localhost:8123/index.html'+os.environ.get('Q',''))
    try:
      pg.wait_for_function('window.__app && document.getElementById("load").hidden', timeout=150000)
    except Exception as e:
      print('TIMEOUT', pg.evaluate('document.getElementById("load").textContent'))
    for spec in sys.argv[2:]:
      a=spec.split(':'); 
      t0=time.time()
      url=pg.evaluate(f'window.__app.shot("{a[0]}",{a[1]},false)')
      import base64
      open(f'{sys.argv[1]}_{a[0]}_{a[1]}.png','wb').write(base64.b64decode(url.split(',')[1]))
      print(spec, round(time.time()-t0,1),'s', pg.evaluate('JSON.stringify({rad:window.__app.radMs,fps:window.__app.fps,backend:document.getElementById("backend").textContent})'))
    seen=set()
    for l in logs:
      if l not in seen: print(l); seen.add(l)
    b.close()
finally:
  srv.terminate()
