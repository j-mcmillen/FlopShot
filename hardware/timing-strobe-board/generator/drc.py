import sys, pcbnew, re, collections
b=pcbnew.LoadBoard(sys.argv[1])
pcbnew.ZONE_FILLER(b).Fill(b.Zones())
rpt=sys.argv[1].replace('.kicad_pcb','.drc.txt')
pcbnew.WriteDRCReport(b, rpt, pcbnew.EDA_UNITS_MILLIMETRES, True)
t=open(rpt).read()
print(re.findall(r'\*\* Found .*',t))
kinds=collections.Counter(re.findall(r'^\[(\w+)\]',t,re.M))
print(dict(kinds))
