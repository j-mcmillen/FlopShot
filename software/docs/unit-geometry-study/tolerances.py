from rig import *
BASE=(.35,.12,15.,-10.,1.)
def ev1(a):
    lab,kw=a; k=dict(B=.35,h=.12,ta=15.,tb=-10.,up=1.); k.update(kw); yaw=k.pop('yaw',0); dz=k.pop('dz',0); k['h']+=dz
    if yaw:   # the unit turned about its middle, ball on the same place
        k['ta']+=yaw; k['tb']+=yaw
    cs,mv=rig(**k)
    if yaw:
        a=np.radians(yaw)
        for c in cs: x=c.C[0]; c.C=np.array([x*np.cos(a),-.67-x*np.sin(a),c.C[2]])
    s=summary(full(cs,mv,(-6,0,6))); return lab,s,fixture_ok(cs)
def drift(cs,mv,change):
    """bias when the real cameras (after `change`) differ from the calibrated ones; both cameras can change. The unit frame moves with camera A."""
    W=[]
    for name,vb,vla,vc,tee in SHOTS:
        n,T,_=table(vc); p0=np.array([0,0,RB+tee]); v=vel(vb,vla,0); t=np.arange(n)*T+T/2; P=p0+v*t[:,None]+.5*G*t[:,None]**2; use=[c.sees(P) for c in cs]; d=L.fit(cs,mv,p0,v,t,use,[True,True],bias=change(cs[1]))[1]; x,y=angles(v),angles(v+d); W.append((100*(y[0]/x[0]-1),y[1]-x[1],y[2]-x[2]))
    W=np.array(W); return np.abs(W).max(0)
if __name__=='__main__':
    J=[('as designed',{})]+[(f'cam A turn {d:+}',dict(ta=15.+d)) for d in(-2,-1,1,2)]+[(f'cam B turn {d:+}',dict(tb=-10.+d)) for d in(-2,-1,1,2)]+[('cam B 1 deg up vs A',dict(upb=2.)),('both tilt +2',dict(up=3.)),('both tilt -2',dict(up=-1.)),('cam B 5 mm higher',dict(dh=.005)),('spacing -5 mm',dict(B=.345)),('spacing +5 mm',dict(B=.355)),('unit turned +3',dict(yaw=3)),('unit turned -3',dict(yaw=-3)),('ball 40 to the target',dict(xm=-.04)),('ball 40 back',dict(xm=.04)),('ball 100 to the target',dict(xm=-.1)),('ball 80 back',dict(xm=.08)),('distance 550',dict(dist=.585)),('distance 750',dict(dist=.785)),('floor level, no mat',dict(dz=.026)),('mat 50 mm',dict(dz=-.024))]
    with ProcessPoolExecutor(8) as ex: 
        for lab,s,f in ex.map(ev1,J): print('%-24s usable %.2f (worst %.2f) club2 %.2f error ratio worst %.2f mean %.2f fixture %s'%(lab,s['okmean'],s['ok'],s['clubmean'],s['worst'],s['mean'],f))
    cs,mv=rig(*BASE); ax={'turn':[0,0,1],'tilt':[1,0,0],'roll':[0,1,0]}
    print('change AFTER the calibration, camera B against A: largest error of all shots, speed % / VLA / HLA')
    R={k:drift(cs,mv,lambda c:Cam(c.lens,c.C,c.R@rot(a,.1).T)) for k,a in ax.items()}
    for k,v in R.items(): print('  %s 0.1 deg:'%k,v.round(2))
    for k,a in (('spacing +0.24 mm (PLA, 10 C)',[.00024,0,0]),('camera B 0.3 mm forward',[0,.0003,0])): print(' ',k,drift(cs,mv,lambda c:Cam(c.lens,c.C+np.array(a),c.R)).round(3))
    print('bending from a front-to-back temperature difference, turn between the cameras (deg) = expansion*dT*350/depth')
    for m,al,dT,h in (('PLA bar 30 mm deep, 5 C',68e-6,5,30),('PLA bar 60 mm deep, 5 C',68e-6,5,60),('aluminium 20 mm, 0.5 C',23e-6,.5,20),('aluminium 40 mm, 0.5 C',23e-6,.5,40)):
        g=np.degrees(al*dT*350/h); print('  %-26s %.3f deg -> speed %.2f%% VLA %.2f HLA %.2f'%(m,g,*(R['turn']*g/.1)))
    print('sag under a 0.5 N push in the middle (3-point, mm): ',{m:round(.5*350**3/(48*E*I),4) for m,E,I in (('PLA 60x5 plate',3000,60*5**3/12),('PLA 60x30 box 3 mm',3000,(60*30**3-54*24**3)/12),('2020 aluminium',69000,7000))})
