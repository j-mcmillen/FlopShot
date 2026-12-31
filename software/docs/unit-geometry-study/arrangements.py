"""Section 5.1 of the study: side by side, vertical and diagonal, each with its best aim, for a timing error of 2.8 ms."""
import os; os.environ['OPENBLAS_NUM_THREADS']='1'
from rig import *
Z28=np.array([NormalDist().inv_cdf((i+.5)/11)*2.8e-3 for i in range(11)])
def cost(s): return .5*min(s['worst'],20)+.5*min(s['mean'],20)+6*(1-s['ok'])+4*(1-s['okmean'])+3*(1-s['club'])+2*(1-s['clubmean'])+(0 if s['fix'] else 3)+(0 if s['rest'] else 3)
def measure(cs,mv,hl):
    L.START=Z28; o=score(cs,mv,hlas=hl); s=summary(o); s['fix']=fixture_ok(cs); return s,o
def best(a):
    lab,kind,B,h,ang=a; b=None
    for ax in (.02,.05,.08,.11):
        for az in (.09,.13,.17):
            for conv in ((0,2.5) if kind!='V' else (0,)):
                r=layout(kind,B,h,0,ax,az,.67,conv,ang); c=cost(measure(*r,(0,))[0])
                if b is None or c<b[0]: b=c,r
    return (lab,*measure(*b[1],(-6,0,6)))
def run(j): return best(j) if len(j)==5 else (j[0],*measure(*(layout('H',.245,.104,-.008,-.008,.089,.67,-.8,0) if j[0]=='present' else rig(.35,.12,15.,-10.,1.)),(-6,0,6)))
if __name__=='__main__':
    J=[('present',),('selected (15, -10)',),('side by side 250','H',.245,.12,0),('side by side 300','H',.30,.12,0),('side by side 350','H',.35,.12,0),('vertical 350','V',.35,.22,90),('diagonal 350','D',.35,.17,45)]
    with ProcessPoolExecutor(4) as ex:
        for lab,s,o in ex.map(run,J): print('%-20s usable mean %.0f%% worst %.0f%% | driver usable %.0f%% HLA %.2f | lob HLA %.2f | club images %.0f%% | worst error ratio %.2f'%(lab,100*s['okmean'],100*s['ok'],100*o['driver']['ok'],o['driver']['hla'],o['lob wedge']['hla'],100*s['clubmean'],s['worst']))
