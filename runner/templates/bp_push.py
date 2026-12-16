# runner-lane: cpu
# runner-lock: repo-clone
# runner-timeout: 3000
# runner-maintenance: yes
# bp_<name>_push: TEMPLATE skeleton (from bp_reorder_push and bp_typebranch_push). Push one doc change to origin main,
# fast-forward only, never force, then sync the installed copy and verify it by SHA-256.
# Fill in: <name>, the base commit, and the base and new SHA-256 values. Add the doc's own checks and push gate where marked.
# Steps every push job keeps:
#   1. verify the staged files against MANIFEST.sha256;
#   2. git fetch; refuse if the checkout is not on main or holds local commits not on origin/main;
#   3. refuse on unexpected checkout changes (untracked .passes and __pycache__ aside) or a non-empty index;
#   4. fast-forward the checkout to origin/main; refuse if the doc differs from the base checked on the box;
#   5. place the staged files, run the doc's checks and push gate; on refusal restore the checkout to the base;
#   6. stage only the expected paths (git diff --cached --name-only --no-renames), commit;
#   7. fetch again; if origin/main moved, leave the commit local and stop (pushes are serial);
#   8. git push origin HEAD:refs/heads/main (never --force); fetch and confirm origin/main is the new commit;
#   9. copy the committed doc to the installed skill folder and compare SHA-256.
import os, sys, shutil, subprocess, hashlib, datetime, ctypes, glob
try: ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00000040)  # Idle priority
except Exception as e: print("priority note", e)
NOWIN = 0x08000000
ENV = dict(os.environ); ENV.update({"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GIT_PAGER": "cat", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
RUNNER_HOME = os.environ.get("RUNNER_HOME") or os.path.expandvars(r"%RUNNER_HOME%")  # the runner folder
STAGE = os.path.join(RUNNER_HOME, "jobs", "staging", "bp-<name>")
C = os.path.join(os.path.expandvars(r"%LOCALAPPDATA%"), "Temp", "video-editing-t1106b")  # the push checkout
INBOX = os.path.join(RUNNER_HOME, "jobs", "inbox")
OUT = os.path.join(STAGE, "outcome-<name>.txt")
lines = []
def say(*a):
    s = " ".join(str(x) for x in a); print(s, flush=True); lines.append(s)
def finish(code):
    os.makedirs(STAGE, exist_ok=True)
    open(OUT, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    sys.exit(code)
def sha(p): return hashlib.sha256(open(p, "rb").read()).hexdigest()
def git(*args):
    r = subprocess.run(["git", "--no-pager", *args], cwd=C, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NOWIN, env=ENV, stdin=subprocess.DEVNULL)
    return r.returncode, (r.stdout + r.stderr).strip()

say("start", datetime.datetime.now().isoformat(timespec="seconds"))
say("other bp_ jobs in inbox:", [os.path.basename(p) for p in glob.glob(os.path.join(INBOX, "bp_*")) if "<name>" not in os.path.basename(p)])
bad = []
for l in open(os.path.join(STAGE, "MANIFEST.sha256"), encoding="utf-8"):
    h, f = l.strip().split("  ", 1); f = f[2:] if f.startswith("./") else f
    if f == "MANIFEST.sha256": continue
    if not os.path.isfile(os.path.join(STAGE, *f.split("/"))) or sha(os.path.join(STAGE, *f.split("/"))) != h: bad.append(f)
say("manifest mismatches", bad)
if bad: say("STOP: staging corrupt"); finish(2)
rc, o = git("fetch", "origin"); say("fetch", rc, o[:300])
if rc: say("STOP: fetch failed"); finish(4)
om = git("rev-parse", "origin/main")[1]; br = git("rev-parse", "--abbrev-ref", "HEAD")[1]; hd = git("rev-parse", "HEAD")[1]
say("origin/main", om, "branch", br, "HEAD", hd)
if br != "main": say("STOP: checkout is not on main"); finish(5)
if hd != om and git("merge-base", "--is-ancestor", hd, om)[0] != 0: say("STOP: checkout HEAD is not on origin/main (local commits?)"); finish(5)
if hd != om:
    rc, o = git("merge", "--ff-only", "origin/main"); say("fast-forward checkout", rc, o[:300])
    if rc: say("STOP: could not fast-forward checkout"); finish(5)
BASE = git("rev-parse", "HEAD")[1]; say("base for commit", BASE)
# TODO: refuse if the doc on main differs from the base checked on the box.
# TODO: place staged files; run the doc's checks and push gate; on refusal: git reset -q --hard BASE; finish(8).
# TODO: git add the expected paths; check git diff --cached --name-only --no-renames; git commit -q -F commit-msg.txt.
git("fetch", "origin"); om2 = git("rev-parse", "origin/main")[1]
if om2 != BASE: say("STOP: origin/main moved before push:", om2, "; commit left local"); finish(10)
rc, o = git("push", "origin", "HEAD:refs/heads/main"); say("push exit", rc); say(o[:800])
git("fetch", "origin"); say("origin/main after push:", git("rev-parse", "origin/main")[1])
if rc: finish(11)
# TODO: sync the committed doc to the installed skill folder and compare SHA-256.
say("DONE")
finish(0)
