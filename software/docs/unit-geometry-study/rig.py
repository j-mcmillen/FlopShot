import os; os.environ['OPENBLAS_NUM_THREADS']='1'
import layouts as L; from layouts import *; from statistics import NormalDist; from concurrent.futures import ProcessPoolExecutor
Z=np.array([NormalDist().inv_cdf((i+.5)/7) for i in range(7)])
SD={'chip':4.,'pitch':2.6,'lob wedge':2.6,'half iron':2.6,'full wedge':2.,'full 6-iron':1.9,'driver':1.5,'low driver':1.5}
def rig(B,h,ta,tb,up,xm=0.,dist=.67,upb=None,dh=0.):
    """ta: turn of camera A to the target, tb: turn of camera B (negative = away from the target); up: tilt up; lens centres at +-B/2"""
    return [Cam.aim('a',[xm-B/2,-dist,h],ta,-up),Cam.aim('b',[xm+B/2,-dist,h+dh],tb,-(up if upb is None else upb))],np.array([0.,1.])
def full(cs,mv,hl=(0,)):
    o={}
    for s in SHOTS: L.START=Z*SD[s[0]]*1e-3; o.update(score(cs,mv,shots=[s],hlas=hl))
    return o
VAR=[(0,0,0),(0,-.085,0),(0,.08,0),(.04,0,0),(-.04,0,0)]     # ball position: normal, 550-ish, 750 mm, 40 mm to either side (unit moved)
def robust(p,hl=(0,)):
    S=[]
    for xm,dd,dh in VAR:
        cs,mv=rig(p[0],p[1],p[2],p[3],p[4],xm,.67+dd); s=summary(full(cs,mv,hl)); s['fix']=fixture_ok(cs); S.append(s)
    c=lambda s:.5*min(s['worst'],20)+.5*min(s['mean'],20)+6*(1-s['ok'])+4*(1-s['okmean'])+3*(1-s['club'])+2*(1-s['clubmean'])+(0 if s['fix'] else 2)
    return 2*c(S[0])+sum(map(c,S[1:])),S
def one(p): return p,*robust(p)
if __name__=='__main__':
    P=[(.35,.12,ta,tb,1.) for ta in (14,15,16,17,18,19,20) for tb in (-14,-12,-10,-8,-6)]
    with ProcessPoolExecutor(8) as ex: R=sorted(ex.map(one,P),key=lambda x:x[1]); 
    for p,c,S in R[:7]+[r for r in R if r[0][2:4]==(16,-8)]: print(p,'cost %.2f'%c,' | '.join('worst %.2f ok %.2f club %.2f/%.2f fx%d'%(s['worst'],s['ok'],s['club'],s['clubmean'],s['fix']) for s in S))
    b=R[0][0]
    P=[(.35,h,b[2],b[3],u) for h in (.09,.105,.12,.135,.15) for u in (-1,0,1,2,3)]+[(B,.12,b[2],b[3],1.) for B in (.33,.34,.36,.37)]
    with ProcessPoolExecutor(8) as ex: R2=sorted(ex.map(one,P),key=lambda x:x[1])
    print('height, tilt, spacing'); [print(p,'cost %.2f'%c,'worst',[round(s['worst'],2) for s in S],'club',round(S[0]['clubmean'],2)) for p,c,S in R2]
