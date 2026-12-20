import sys, pcbnew
b=pcbnew.LoadBoard(sys.argv[1]); mm=pcbnew.ToMM
import os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from outline import OX, OY, H as BH, XL, XR
boxes=[]
for fp in b.GetFootprints():
    side='B' if fp.IsFlipped() else 'F'
    lay=pcbnew.B_CrtYd if side=='B' else pcbnew.F_CrtYd
    xs=[];ys=[]
    for g in fp.GraphicalItems():
        if g.GetLayer()==lay:
            bb=g.GetBoundingBox(); xs+=[bb.GetLeft(),bb.GetRight()]; ys+=[bb.GetTop(),bb.GetBottom()]
    if not xs:
        bb=fp.GetBoundingBox(False,False); xs=[bb.GetLeft(),bb.GetRight()]; ys=[bb.GetTop(),bb.GetBottom()]
    boxes.append((fp.GetReference(),side,mm(min(xs))-OX,mm(max(xs))-OX,mm(min(ys))-OY,mm(max(ys))-OY))
n=0
for i,a in enumerate(boxes):
    if a[2]<XL+0.3 or a[3]>XR-0.3 or a[4]<0.3 or a[5]>BH-0.3:
        if not a[0].startswith('J1'): print('EDGE',a[0],[round(v,2) for v in a[2:]]); n+=1
    for c in boxes[i+1:]:
        if a[1]==c[1] and a[2]<c[3]-0.01 and c[2]<a[3]-0.01 and a[4]<c[5]-0.01 and c[4]<a[5]-0.01:
            h,o=(a,c) if a[0][0]=='H' and a[0][1:].isdigit() else (c,a) if c[0][0]=='H' and c[0][1:].isdigit() else (None,None)
            if h:          # a mounting hole's keep-clear area is a circle, not its bounding square
                hx,hy,hr=(h[2]+h[3])/2,(h[4]+h[5])/2,(h[3]-h[2])/2
                dx=max(o[2]-hx,0,hx-o[3]); dy=max(o[4]-hy,0,hy-o[5])
                if (dx*dx+dy*dy)**0.5>=hr-0.01: continue
            print('OVERLAP',a[0],c[0],a[1],[round(v,2) for v in a[2:]],[round(v,2) for v in c[2:]]); n+=1
# THT pads against everything on the other side's SMD pads
pads=[]
for fp in b.GetFootprints():
    for p in fp.Pads():
        bb=p.GetBoundingBox()
        pads.append((fp.GetReference(),p.GetNumber(),p.GetNetname(),p.GetAttribute()==pcbnew.PAD_ATTRIB_PTH or p.GetAttribute()==pcbnew.PAD_ATTRIB_NPTH,
                     mm(bb.GetLeft())-OX,mm(bb.GetRight())-OX,mm(bb.GetTop())-OY,mm(bb.GetBottom())-OY, 'B' if fp.IsFlipped() else 'F'))
for i,a in enumerate(pads):
    for c in pads[i+1:]:
        if a[0]==c[0]: continue
        if not (a[3] or c[3]) and a[8]!=c[8]: continue
        g=0.25
        if a[4]<c[5]+g and c[4]<a[5]+g and a[6]<c[7]+g and c[6]<a[7]+g and a[2]!=c[2]:
            print('PADS CLOSE',a[0],a[1],c[0],c[1]); n+=1
print('issues',n)
