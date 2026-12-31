"""Step 1b: score any two-camera layout for all shot types. Units m, s, degrees. See cams.py for the frame."""
import numpy as np, json, sys, os
from cams import *
SIG=0.9   # px per axis, from the real shots (validate2.py)
#  name            ball  VLA  club  tee
SHOTS=[('chip',        7, 25,  6, 0),('pitch',      14, 35, 12, 0),('lob wedge',  20, 50, 20, 0),('half iron',  27, 14, 20, 0),
       ('full wedge', 42, 28, 36, 0),('full 6-iron',55, 16, 40, 0),('driver',     70, 11, 48,.04),('low driver', 65,  4, 48,.04)]
def table(vc):   # radar_flash_table of the firmware 0.15.1 (radar_speed.c): ball flashes, ball period, club period
    for lim,n,b,c in ((8,8,8.5,5.0),(10,7,4.4,5.0),(25,8,3.5,3.5),(99,8,2.0,1.75)):
        if vc<lim: return n,b*1e-3,c*1e-3
START=np.array([-1.28,-.52,0,.52,1.28])*2.8e-3     # start error of the flashes: 2.8 ms RMS (bench result of #546)
FIX=None
def layout(kind,B,h,xm,ax,az,dist,conv=0.0,ang=45):
    """mid point of the cameras (xm,-dist,h); both look at a point (ax,az) in the plane of the target line; conv: extra turn apart (+) in degrees."""
    a=np.radians({'H':0,'V':90}.get(kind,ang)); d=np.array([np.cos(a),0,np.sin(a)])*B/2; m=np.array([xm,-dist,h]); C=[m-d,m+d]; cs=[]
    for k,(c,l) in enumerate(zip(C,'ab')):
        v=np.array([ax,0,az])-c; yaw=np.degrees(np.arctan2(v[0],v[1])); pit=np.degrees(np.arctan2(-v[2],np.hypot(v[0],v[1])))
        s=-1 if k==0 else 1; cs.append(Cam.aim(l,c,yaw+s*conv*np.cos(a),pit-s*conv*np.sin(a)))
    n=np.array([-np.sin(-a),np.cos(a)]); return cs,np.array([np.sin(a),np.cos(a)])   # image direction across the baseline
def fit(cams,mv,p0,v,t,use,rs,bias=None):
    n=11; F=np.zeros((n,n)); F[3:6,3:6]=np.eye(3)/.003**2; F[10,10]=1.; b=np.zeros(n); e=1e-5; E=np.concatenate([np.eye(3),-np.eye(3)])*e
    tt=np.concatenate([[0.],t]); P=np.vstack([p0,p0+v*t[:,None]+.5*G*t[:,None]**2])
    for k,c in enumerate(cams):
        w=np.concatenate([[rs[k]/.6**2],use[k]/SIG**2]); 
        if not w.any(): continue
        u=c.project(P[:,None]+E); j=np.moveaxis((u[:,:3]-u[:,3:])/(2*e),1,2)
        A=np.zeros((len(tt),2,n)); A[:,:,:3]=j; A[1:,:,3:6]=j[1:]; A[1:,:,6:9]=j[1:]*tt[1:,None,None]; A[1:,:,9]=-np.einsum('nij,nj->ni',j[1:],v+G*tt[1:,None])
        if k==1: A[:,:,10]=mv
        F+=np.einsum('n,nki,nkj->ij',w,A,A)
        if bias is not None and k==1: b+=np.einsum('n,nki,nk->i',w,A,bias.project(P)-c.project(P))
    d=np.sqrt(np.maximum(np.diag(F),1e-12)); I=np.linalg.pinv(F/np.outer(d,d),rcond=1e-13)/np.outer(d,d); return I[6:9,6:9],(I@b)[6:9]
def score(cs,mv,full=False,shots=SHOTS,hlas=(-6,0,6)):
    out={}
    for name,vb,vla,vc,tee in shots:
        n,T,Tc=table(vc); p0=np.array([0,0,RB+tee]); rs=[bool(c.sees(p0)) for c in cs]; q=[];nb=[];na=[];two=[]
        for hla in hlas:
            v=vel(vb,vla,hla)
            for s in START:
                t=s+np.arange(n)*T; t=t[t>1e-4]; P=p0+v*t[:,None]+.5*G*t[:,None]**2; use=[c.sees(P) for c in cs]
                b=int((use[0]&use[1]).sum()); m=int(use[0].sum()+use[1].sum()); nb.append(b); na.append(m)
                ok=m>=4 and b>=1 and any(rs); two.append(ok); q.append(sigmas(v,fit(cs,mv,p0,v,t,use,rs)[0]) if ok else (30,30,30))
        q=np.array(q); 
        # club head: sphere of 45 mm radius on an arc, 4 club flashes before the predicted impact
        k=[]
        for s in START:
            tc=s-Tc*np.arange(1,5); tc=tc[tc<-1e-4]; x=vc*tc-.03; Pc=np.stack([x,x*x*.35,.035+tee*.5+x*x*.42],-1); k.append(int((cs[0].sees(Pc,.045)&cs[1].sees(Pc,.045)).sum()))
        out[name]=dict(ok=float(np.mean(two)),both=float(np.mean(nb)),all=float(np.mean(na)),rest=all(rs),sp=float(np.quantile(q[:,0],.75)),vla=float(np.quantile(q[:,1],.75)),hla=float(np.quantile(q[:,2],.75)),club2=float(np.mean(np.array(k)>=2)),club=float(np.mean(k)))
    return out
def fixture_ok(cs):
    global FIX
    if FIX is None:
        from flopshot.synth.study.fixture import design_balls
        FIX=np.array(list(design_balls().values()))
    P=FIX.copy(); P[:,1]=FIX[:,1]; return bool(all(c.sees(P,.0214).all() for c in cs))
def summary(o):
    e=[max(x['sp']/1,x['vla']/.5,x['hla']/.5) for x in o.values()]
    return dict(worst=max(e),mean=float(np.mean(e)),ok=min(x['ok'] for x in o.values()),okmean=float(np.mean([x['ok'] for x in o.values()])),both=min(x['both'] for x in o.values()),club=min(x['club2'] for x in o.values()),clubmean=float(np.mean([x['club2'] for x in o.values()])),rest=all(x['rest'] for x in o.values()))
