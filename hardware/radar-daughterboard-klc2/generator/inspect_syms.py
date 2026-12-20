import sys, copy
from sexp import *
import os as _os
# KiCad's own symbol libraries. Set KICAD_SYMBOL_DIR when they are not in the Linux default place.
LIB=_os.environ.get('KICAD_SYMBOL_DIR', '/usr/share/kicad/symbols').rstrip('/')+'/'
_cache={}
def load_lib(lib):
    if lib not in _cache:
        import os
        here=os.path.dirname(os.path.abspath(__file__))
        # project libraries sit beside these scripts or one folder up; everything else is KiCad's own
        path=next((p for p in (os.path.join(here,lib+'.kicad_sym'),os.path.join(here,'..',lib+'.kicad_sym')) if os.path.exists(p)), LIB+lib+'.kicad_sym')
        _cache[lib]=parse(open(path).read())
    return _cache[lib]
def get_symbol(lib, name):
    L=load_lib(lib)
    for s in find(L,'symbol'):
        if s[1]==name:
            ext=first(s,'extends')
            if ext:
                base=copy.deepcopy(get_symbol(lib, ext[1]))
                # rename base and sub units
                oldname=base[1]; base[1]=name
                for sub in find(base,'symbol'):
                    sub[1]=sub[1].replace(oldname,name,1)
                # override properties
                props={p[1]:p for p in find(s,'property')}
                for k,p in enumerate(base):
                    if isinstance(p,list) and p[0]=='property' and p[1] in props:
                        base[k]=props[p[1]]
                return base
            return copy.deepcopy(s)
    raise KeyError(lib+':'+name)
def pins(sym):
    out=[]
    for sub in find(sym,'symbol'):
        unit=int(sub[1].rsplit('_',2)[1])
        for p in find(sub,'pin'):
            at=first(p,'at'); ln=first(p,'length')
            out.append(dict(unit=unit, type=str(p[1]), name=first(p,'name')[1], num=first(p,'number')[1], x=float(at[1]), y=float(at[2]), ang=int(float(at[3])) if len(at)>3 else 0, len=float(ln[1])))
    return out
if __name__=='__main__':
    for spec in sys.argv[1:]:
        lib,name=spec.split(':')
        s=get_symbol(lib,name)
        fp=[p[2] for p in find(s,'property') if p[1]=='Footprint']
        print('==',spec,'fp=',fp)
        for p in pins(s): print('   u%d %-4s %-12s %-14s (%g,%g) a%d len %g'%(p['unit'],p['num'],p['name'],p['type'],p['x'],p['y'],p['ang'],p['len']))
