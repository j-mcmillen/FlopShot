# env.sh : source this on Windows (Git Bash) before sch.sh / run_all.sh / fab.sh. Paths of a default KiCad 10 install.
K="/c/Program Files/KiCad/10.0"
export KICAD_SYMBOL_DIR="$K/share/kicad/symbols" KICAD_FOOTPRINT_DIR="$K/share/kicad/footprints"
export KPYTHON="$K/bin/python.exe" PATH="$K/bin:$PATH"
export PYTHON="${PYTHON:-python3}"
export PYTHONHASHSEED=0
