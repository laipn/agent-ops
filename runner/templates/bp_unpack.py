# runner-lane: cpu
# runner-lock: repo-clone
# runner-timeout: 300
# runner-maintenance: yes
# bp_<name>_unpack: TEMPLATE (from bp_reorder_unpack and bp_typebranch_unpack). Unpack bp-<name>.zip into
# jobs\staging\bp-<name> and verify its MANIFEST.sha256. Changes nothing in any repository.
# Fill in: <name>, <zip sha256>.
import os, sys, hashlib, zipfile
RUNNER_HOME = os.environ.get("RUNNER_HOME") or os.path.expandvars(r"%RUNNER_HOME%")  # the runner folder
STAGE = os.path.join(RUNNER_HOME, "jobs", "staging", "bp-<name>")
Z = os.path.join(STAGE, "bp-<name>.zip")
OUT = os.path.join(STAGE, "unpack-<name>.txt")
EXPECT = "<zip sha256>"
lines = []
def say(*a):
    s = " ".join(str(x) for x in a); print(s, flush=True); lines.append(s)
def sha(p): return hashlib.sha256(open(p, "rb").read()).hexdigest()
say("zip sha256", sha(Z), "expected", EXPECT)
if sha(Z) != EXPECT:
    say("STOP: zip corrupt"); open(OUT, "w").write("\n".join(lines)); sys.exit(2)
with zipfile.ZipFile(Z) as z: z.extractall(STAGE); say("extracted", len(z.namelist()))
bad = []
for l in open(os.path.join(STAGE, "MANIFEST.sha256"), encoding="utf-8"):
    h, f = l.strip().split("  ", 1); f = f[2:] if f.startswith("./") else f
    if sha(os.path.join(STAGE, *f.split("/"))) != h: bad.append(f)
say("manifest mismatches", bad)
say("DONE" if not bad else "STOP: manifest mismatch")
open(OUT, "w", encoding="utf-8").write("\n".join(lines) + "\n")
sys.exit(0 if not bad else 3)
