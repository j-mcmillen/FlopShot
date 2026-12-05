#!/usr/bin/env python3
"""Write the board rules and net class into a .kicad_pro. pcbnew rewrites the project file on save,
so this is run after every save.  Usage: python3 projset.py <file.kicad_pro> [base.kicad_pro]"""
import json, sys
dst = sys.argv[1]
d = json.load(open(sys.argv[2] if len(sys.argv) > 2 else dst))
ds = d['board']['design_settings']
ds.setdefault('rules', {}).update({
    'min_clearance': 0.2, 'min_track_width': 0.25, 'min_via_diameter': 0.5, 'min_via_annular_width': 0.1,
    'min_through_hole_diameter': 0.3, 'min_copper_edge_clearance': 0.3, 'min_hole_clearance': 0.25,
    'min_hole_to_hole': 0.25, 'min_resolved_spokes': 1, 'min_text_height': 0.8, 'min_text_thickness': 0.08,
    'min_silk_clearance': 0.0})
ds['track_widths'] = [0.0, 0.25, 0.5, 1.0, 1.5, 2.0, 2.5]
ds['via_dimensions'] = [{'diameter': 0.0, 'drill': 0.0}, {'diameter': 0.6, 'drill': 0.3}, {'diameter': 0.8, 'drill': 0.4}]
sev = ds.setdefault('rule_severities', {})
sev['lib_footprint_issues'] = 'ignore'      # footprints are embedded copies; library differences are not errors
sev['lib_footprint_mismatch'] = 'ignore'
c = d['net_settings']['classes'][0]
c.update({'clearance': 0.2, 'track_width': 0.25, 'via_diameter': 0.6, 'via_drill': 0.3})
json.dump(d, open(dst, 'w'), indent=2)
