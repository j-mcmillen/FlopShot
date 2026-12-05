import sys, json, collections
from sexp import *
out=sys.argv[1]
n=parse(open(out+'/board.net').read())
exp=json.load(open(out+'/expected_nets.json'))
POWER=('GND','+3V3','+5V','+15V')
got={}
for net in find(first(n,'nets'),'net'):
    name=first(net,'name')[1]
    for x in find(net,'node'):
        got['%s.%s'%(first(x,'ref')[1],first(x,'pin')[1])]=name
errs=[]; grp={}
for k,v in exp.items():
    if k.startswith('#'): continue
    g=got.get(k)
    if g is None: errs.append('pin missing from KiCad netlist: '+k); continue
    if v is None:
        if not g.startswith('unconnected-'): errs.append('%s should be unconnected, is on %s'%(k,g))
    elif v.startswith('~'):
        grp.setdefault(v,set()).add(g)
    else:
        want = v if v in POWER else '/'+v
        if g!=want: errs.append('%s expected %s got %s'%(k,want,g))
for name,nets_ in grp.items():
    if len(nets_)!=1: errs.append('unnamed link %s spans nets %s'%(name,nets_)); continue
    net=next(iter(nets_))
    members={k for k,g in got.items() if g==net}
    want={k for k,v in exp.items() if v==name}
    if members!=want: errs.append('unnamed link %s has pins %s, wanted %s'%(name,sorted(members),sorted(want)))
for k,g in got.items():
    if k not in exp: errs.append('pin not in design intent: %s on %s'%(k,g))
comps=find(first(n,'components'),'comp')
nofp=[first(c,'ref')[1] for c in comps if not first(c,'footprint') or not first(c,'footprint')[1]]
nets=collections.Counter(got.values())
single=[k for k,c in nets.items() if c==1 and not k.startswith('unconnected-')]
print('components:',len(comps),' pins:',len(got),' nets:',len([k for k in nets if not k.startswith('unconnected-')]))
print('no footprint:',sorted(nofp))
print('single-pin nets:',single)
print('ERRORS:',len(errs))
for e in errs[:40]: print('  ',e)
