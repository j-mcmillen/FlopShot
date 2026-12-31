"""General camera model for issue #621. Any number of cameras, any pose, the MEASURED lenses (calibration of 29 December).
Mat frame: X = target line (+ to the target), Y = away from the unit (to the player), Z = up; origin on the mat below the ball."""
import numpy as np
RB=0.021335; G=np.array([0,0,-9.81])
LENS={'a':(1371.90,1370.10,646.17,388.84,(-0.39573,0.33512,-0.000408,0.004138,-0.34774)),
      'b':(1371.08,1371.04,659.96,370.96,(-0.39834,0.34329,-0.0000701,0.001849,-0.31780))}
W,H=1280,800
def rot(axis,deg):
    a=np.asarray(axis,float); a=a/np.linalg.norm(a); t=np.radians(deg); K=np.array([[0,-a[2],a[1]],[a[2],0,-a[0]],[-a[1],a[0],0]])
    return np.eye(3)+np.sin(t)*K+(1-np.cos(t))*K@K
class Cam:
    def __init__(s,lens,C,R): s.lens=lens; s.C=np.asarray(C,float); s.R=np.asarray(R,float)   # R rows: image right, image down, forward
    @classmethod
    def aim(cls,lens,C,yaw,pitch):
        """yaw: + turns to the target; pitch: + turns down (degrees)."""
        y,p=np.radians(yaw),np.radians(pitch); f=np.array([np.sin(y)*np.cos(p),np.cos(y)*np.cos(p),-np.sin(p)])
        r=np.array([np.cos(y),-np.sin(y),0]); return cls(lens,C,np.array([r,np.cross(f,r),f]))
    def cam(s,P): return (np.asarray(P)-s.C)@s.R.T
    def px(s,q):
        fx,fy,cx,cy,(k1,k2,p1,p2,k3)=LENS[s.lens]; z=np.maximum(q[...,2],1e-6); x=q[...,0]/z; y=q[...,1]/z; r2=x*x+y*y
        rr=np.minimum(r2,0.62); d=1+k1*rr+k2*rr**2+k3*rr**3   # monotonic in the used range; clamp outside it
        return np.stack([fx*(x*d+2*p1*x*y+p2*(r2+2*x*x))+cx,fy*(y*d+p1*(r2+2*y*y)+2*p2*x*y)+cy],-1)
    def project(s,P): return s.px(s.cam(P))
    def sees(s,P,rad=RB,margin=2):
        """The full sphere is in the picture."""
        q=s.cam(P); ok=q[...,2]>0.1
        for a in np.arange(8)*np.pi/4:
            u=s.px(q+rad*np.array([np.cos(a),np.sin(a),0])); ok&=(u[...,0]>margin)&(u[...,0]<W-margin)&(u[...,1]>margin)&(u[...,1]<H-margin)
        r2=(q[...,0]**2+q[...,1]**2)/np.maximum(q[...,2],1e-6)**2
        return ok&(r2<0.6)
def flight(p0,v,t): t=np.asarray(t)[...,None]; return p0+v*t+0.5*G*t*t
def vel(speed,vla,hla):
    a,b=np.radians(vla),np.radians(hla); return speed*np.array([np.cos(a)*np.cos(b),np.cos(a)*np.sin(b)*1.0,np.sin(a)])
def angles(v): return np.linalg.norm(v),np.degrees(np.arctan2(v[2],np.hypot(v[0],v[1]))),np.degrees(np.arctan2(v[1],v[0]))
def covariance(cams,p0,v,t,use,sig,rest_seen,rest_sig=None,down=1.0,launch=0.003,g=G):
    """Covariance of v from one joint fit like the flight fit of #644: rest(3), launch offset(3), v(3), launch time, vertical move of camera 2.
    use[c][i]: camera c measures flash i. t: true time after the launch."""
    n=11; F=np.zeros((n,n)); e=1e-5
    F[3:6,3:6]+=np.eye(3)/launch**2; F[10,10]+=1/down**2
    def J(c,P): return np.stack([(c.project(P+e*u)-c.project(P-e*u))/(2*e) for u in np.eye(3)],-1)
    for k,c in enumerate(cams):
        mv=np.array([0.,1.]) if k==1 else np.zeros(2)
        if rest_seen[k]:
            A=np.zeros((2,n)); A[:,:3]=J(c,p0); A[:,10]=mv; F+=A.T@A/(rest_sig or sig)**2
        P=p0+v*t[:,None]+0.5*g*t[:,None]**2; Js=J(c,P)
        for i in np.nonzero(use[k])[0]:
            A=np.zeros((2,n)); j=Js[i]; A[:,:3]=j; A[:,3:6]=j; A[:,6:9]=j*t[i]; A[:,9]=-j@(v+g*t[i]); A[:,10]=mv; F+=A.T@A/sig**2
    d=np.sqrt(np.maximum(np.diag(F),1e-12)); 
    try: return (np.linalg.inv(F/np.outer(d,d)+1e-13*np.eye(n))/np.outer(d,d))[6:9,6:9]
    except np.linalg.LinAlgError: return np.eye(3)*1e6
def sigmas(v,C):
    """speed %, VLA deg, HLA deg"""
    s,h=np.linalg.norm(v),np.hypot(v[0],v[1]); a=v/s; b=np.array([-v[0]*v[2]/h,-v[1]*v[2]/h,h])/s**2; c=np.array([-v[1],v[0],0])/h**2
    return 100/s*np.sqrt(a@C@a),np.degrees(np.sqrt(b@C@b)),np.degrees(np.sqrt(c@C@c))
