"""Preview nine V5 slides. Optional PDF after approval. Python Playwright, Chromium and Poppler."""
import argparse, re, subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('html',type=Path)
p.add_argument('folder',type=Path)
p.add_argument('--browser')
p.add_argument('--pdf',action='store_true')
a=p.parse_args()
a.folder.mkdir(parents=True,exist_ok=False)
with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path=a.browser)
    page=b.new_page(viewport={'width':1240,'height':800})
    page.set_content(a.html.read_text(encoding='utf-8'),wait_until='load')
    page.evaluate('document.fonts.ready.then(()=>true)')
    slides=page.locator('.slide')
    if slides.count()!=9:
        raise ValueError('Ожидаются 9 слайдов')
    issues=[]
    for n,el in enumerate(slides.all(),1):
        el.screenshot(path=str(a.folder/f'{n:02}.png'))
        over=el.evaluate("""s=>[s,...s.querySelectorAll('*')].filter(e=>
        (e.clientWidth&&e.scrollWidth>e.clientWidth+3)||(e.clientHeight&&e.scrollHeight>e.clientHeight+3)
        ||(e.tagName==='IMG'&&!e.naturalWidth)).map(e=>[e.tagName,e.className])""")
        if over:
            issues.append((n,over))
    if issues:
        raise ValueError(('Проверьте переполнение или фото',issues))
    if a.pdf:
        page.add_style_tag(content='@page{size:1100px 618.75px;margin:0} @media print{body{margin:0!important}.slide:last-child{page-break-after:auto}}')
        file=a.folder/(a.html.stem+'.pdf')
        page.pdf(path=str(file),prefer_css_page_size=True,print_background=True)
        fonts=subprocess.check_output(['pdffonts',str(file)],text=True).splitlines()[2:]
        info=subprocess.check_output(['pdfinfo',str(file)],text=True)
        if not re.search(r'Pages:\s+9\b',info) or not fonts or not any('Manrope' in x for x in fonts) or not all(x.split()[-5]=='yes' for x in fonts):
            raise ValueError(('Проверьте число страниц и встраивание Manrope',fonts))
        subprocess.run(['pdftoppm','-scale-to','1100','-png',str(file),str(a.folder/'pdf')],check=True)
    b.close()
