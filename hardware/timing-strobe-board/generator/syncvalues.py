"""syncvalues.py <netlist> <board in> <board out> : copy each part's value from the netlist onto its footprint.
Used when values change and the board is not placed and routed again (rev N: R102, D2). Tracks and vias are not touched.
The project file and the rule file of the source are copied to the new name: the next step fills the copper zones, and
the fill follows those rules. Without them the front ground fill comes out different."""
import sys, re, os, shutil, pcbnew
net, src, dst = sys.argv[1:4]
t = open(net).read()
vals = dict(re.findall(r'\(comp \(ref "([^"]+)"\)\s*\(value "([^"]*)"\)', t))
b = pcbnew.LoadBoard(src); n = 0
for fp in b.GetFootprints():
    v = vals.get(fp.GetReference())
    if v is not None and fp.GetValue() != v:
        print('  %s: %s -> %s' % (fp.GetReference(), fp.GetValue(), v)); fp.SetValue(v); n += 1
b.Save(dst)
if os.path.abspath(src) != os.path.abspath(dst):
    for ext in ('.kicad_pro', '.kicad_dru'):
        s = src.replace('.kicad_pcb', ext)
        if os.path.exists(s): shutil.copyfile(s, dst.replace('.kicad_pcb', ext))
print('values changed: %d' % n)
