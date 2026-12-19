"""Заполняет эталон Call-Talk V4 (1 кейс). Считает экономику, сроки с бонусом, периоды и гарантию.
После сборки обязательно запустить validate_kp_v4.py."""
import argparse, hashlib, html, json, math, re
from pathlib import Path

def require(ok, reason):
    if not ok:
        raise ValueError(reason)

def amount(x):
    return f'{x:,.0f}'.replace(',', ' ')

def form(n, one, few, many):
    return many if 11 <= n % 100 <= 14 else one if n % 10 == 1 else few if 2 <= n % 10 <= 4 else many

def term_text(total):
    whole=int(math.floor(total+1e-9)); weeks=int(round((total-whole)*4))
    if weeks==4: whole,weeks=whole+1,0
    parts=[]
    if whole: parts.append(f'{whole} '+form(whole,'месяц','месяца','месяцев'))
    if weeks: parts.append(f'{weeks} '+form(weeks,'неделя','недели','недель'))
    return ' + '.join(parts)

def calc(cfg):
    require(len(cfg['variants']) == 2, 'Нужны два варианта')
    check, conv, margin = (cfg[k] for k in ('avg_check_rub','conversion','margin'))
    require(check>0 and 0<conv<=1 and 0<margin<=1, 'Проверьте чек, конверсию и маржу')
    boxes, touches = cfg['boxes'], cfg['touches']
    d = {'КОМПАНИЯ':cfg['client'], 'ЧИСЛО_ЯЩИКОВ':boxes, 'ЧИСЛО_КАСАНИЙ':touches,
         'ОХВАТ_1_МЕСЯЦ':amount(cfg.get('first_contacts',60*boxes)),
         'ОХВАТ_ДАЛЕЕ_МЕСЯЦ':amount(cfg.get('monthly_contacts',150*boxes))}
    for i,v in enumerate(cfg['variants'],1):
        periods=v['periods']
        require(len(periods)==2,'Нужны два периода')
        counts=[p['contacts'] for p in periods]
        for p in periods:
            require(p['contacts']>0 and 0<=p['rate_low']<=p['rate_high']<=1,'Проверьте охват и отклик')
        total=v['months']+v.get('bonus_months',0)
        if 'bonus_months' in v:
            expected=round((total-1)*cfg.get('monthly_contacts',150*boxes))
            require(counts==[cfg.get('first_contacts',60*boxes),expected],'Охват не соответствует бонусу')
        lo,hi=([round(p['contacts']*p[k]) for p in periods] for k in ['rate_low','rate_high'])
        leads=v['leads_calc']
        require(isinstance(leads,int) and sum(lo)<=leads<=sum(hi),'Число лидов вне прогноза')
        fixed=v['months']*v['monthly_fixed_rub']
        budget=fixed+leads*v['lead_price_rub']
        deals=round(leads*conv)
        revenue=leads*conv*check
        profit=revenue*margin-budget
        pay=math.ceil(budget/(check*margin))
        data=dict(ФИКС_МЕС=amount(v['monthly_fixed_rub']),ЦЕНА_ЛИДА=amount(v['lead_price_rub']),
                  ФИКС_ВСЕГО=amount(fixed),КОНТАКТЫ=amount(sum(counts)),ПИСЬМА=amount(sum(counts)*touches),
                  ПРОГНОЗ=f'{sum(lo)}–{sum(hi)}',ДОГОВОРЫ=f"≈ {deals} "+form(deals,'сделка','сделки','сделок'),
                  ОКУПАЕМОСТЬ=('Со ' if pay==2 else 'С ')+f'{pay}-го договора',
                  ВЫРУЧКА=amount(revenue)+' рублей',ПРИБЫЛЬ=amount(profit)+' рублей',БЮДЖЕТ=amount(budget)+' рублей',
                  СРОК_ТЕКСТ=term_text(total),ПЕРИОД_1='1-й месяц',ПЕРИОД_2='Еще '+term_text(total-1))
        if 'guarantee_leads' in v:
            g=int(v['guarantee_leads'])
            require(g<=sum(lo),'Гарантия выше нижней границы прогноза')
            require(leads>=g,'Расчет лидов ниже гарантии')
            data['ГАРАНТИЯ_ЛИДОВ']=str(g)
        if cfg.get('mode')=='terms':
            data['НАЗВАНИЕ']=term_text(total)
        for j,c in enumerate(counts):
            data[f'КОНТАКТЫ_{j+1}']=amount(c)
            data[f'ПИСЬМА_{j+1}']=amount(c*touches)
            data[f'ЛИДЫ_{j+1}']=f'{lo[j]}–{hi[j]}'
        d.update({f'ВАРИАНТ_{i}_{k}':v for k,v in data.items()})
    return d

def render(source,cfg,fields):
    d=calc(cfg)
    require(not set(fields).intersection(d),'Не задавайте вычисляемые поля вручную')
    d.update(fields)
    total=0
    for j in range(1,6):
        key=f'ЧИСЛО_{j}'
        value=int(''.join(str(d[key]).split()))
        require(value>0,'Проверьте численность')
        total+=value
        d[key]=amount(value)
    d['ВСЕГО']=amount(total)
    for k,forms,old in [('КЕЙС_ЛИДЫ',('лид','лида','лидов'),'лида'),('КЕЙС_СДЕЛКИ',('сделка','сделки','сделок'),'сделок')]:
        word=form(int(''.join(str(d[k]).split())),*forms)
        tag='{{'+k+'}}'
        left,sep,right=source.partition(tag)
        require(sep and ('>'+old+'<') in right[:250],k)
        source=left+sep+right.replace('>'+old+'<','>'+word+'<',1)
    source=re.sub('<title>.*?</title>',lambda _:'<title>'+html.escape(cfg['client'])+' | Call-Talk</title>',source,count=1)
    def fill(m):
        k=m[1]
        v=d.get(k)
        require(v is not None and str(v).strip() and '{{' not in str(v),'Пустое поле '+k)
        return html.escape(str(v),quote=False)
    return re.sub(r'\{\{([^{}]+)\}\}',fill,source)

SHA='2ae1adc61c1b1eba991c5d38f9ad539a9255557e'  # обновлять вместе с эталоном и валидатором

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('config',type=Path)
    p.add_argument('fields',type=Path)
    p.add_argument('output',type=Path,nargs='?')
    p.add_argument('--reference',type=Path,default=Path(__file__).with_name('CALL-TALK_Эталон_КП_9_слайдов_v4.html'))
    a=p.parse_args()
    raw=a.reference.read_bytes()
    require(hashlib.sha1(f'blob {len(raw)}\0'.encode()+raw).hexdigest()==SHA,'Проверьте новую версию эталона')
    source=raw.decode()
    cfg=json.loads(a.config.read_text(encoding='utf-8'))
    if not a.output:
        keys=sorted(set(re.findall(r'\{\{([^{}]+)\}\}',source))-set(calc(cfg))-{'ВСЕГО'})
        with a.fields.open('x',encoding='utf-8') as f:
            json.dump(dict.fromkeys(keys,''),f,indent=2,ensure_ascii=False)
    else:
        result=render(source,cfg,json.loads(a.fields.read_text(encoding='utf-8')))
        with a.output.open('x',encoding='utf-8') as f:
            f.write(result)
