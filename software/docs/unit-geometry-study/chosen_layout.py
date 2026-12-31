from rig import *
import json
Q=[('chosen',(.35,.12,15.,-10.,1.),0,.67),('chosen, 585 mm',(.35,.12,15.,-10.,1.),0,.585),('chosen, 785 mm',(.35,.12,15.,-10.,1.),0,.785)]
def g(a):
    n,p,x,d=a; cs,mv=rig(*p,x,d); return n,full(cs,mv,(-6,0,6)),fixture_ok(cs)
if __name__=='__main__':
    with ProcessPoolExecutor(4) as ex:
        for n,o,f in ex.map(g,Q):
            print(n,'fixture',f)
            for k,x in o.items(): print('  %-12s usable %.0f%% both %.1f speed %.2f%% VLA %.2f HLA %.2f club2 %.0f%%'%(k,100*x['ok'],x['both'],x['sp'],x['vla'],x['hla'],100*x['club2']))
