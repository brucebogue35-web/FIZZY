"""FIZZY upgrade sign (2.2.2).

Every FIZZY program (node, pool, miner, FIZZY HQ, miner dashboard, explorer, pool page) asks the OFFICIAL FIZZY
servers which version they run - the seed nodes in params.SEEDS and params.OFFICIAL_POOL - every 10 minutes.
The highest version found there is the LATEST FIZZY version. If this copy is older, a big
"UPGRADE TO vX LATEST" sign is shown on every screen and dashboard. Once the owner upgrades, this copy is no
longer older and the sign goes away by itself.

Only the official servers are trusted for this, so nobody else can put up a fake sign by claiming "version 99".
Not a chain rule: it changes nothing about blocks, payments or fees."""
import json
import re
import threading
import time
import urllib.request

import params as P
from fizzy_version import VERSION

CHECK_EVERY = 600          # seconds between checks of the official servers
DOWNLOAD = "https://github.com/brucebogue35-web"   # where FIZZY releases are published


def vtuple(v):
    """'2.2.2' -> (2, 2, 2). Anything that is not a plain version number counts as (0,)."""
    v = str(v or "").strip().lstrip("vV")
    if not re.fullmatch(r"\d{1,4}(\.\d{1,4}){0,3}", v):
        return (0,)
    t = tuple(int(x) for x in v.split("."))
    while len(t) > 1 and t[-1] == 0:
        t = t[:-1]
    return t


def is_older(mine, latest):
    return vtuple(mine) < vtuple(latest)


def official_urls():
    if P.NETWORK != "mainnet":         # test networks have no official servers: never show the sign
        return []
    urls = [s.rstrip("/") + "/info" for s in P.SEEDS]
    urls.append(P.OFFICIAL_POOL.rstrip("/") + "/pool/stats")
    return urls


def _fetch_version(url, timeout=6):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "FIZZY/%s" % VERSION})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            v = str(json.loads(r.read(200000)).get("version") or "")[:12]
        return v if vtuple(v) != (0,) else None
    except Exception:
        return None


def message(latest):
    return "UPGRADE TO v%s LATEST VERSION OF FIZZYCOIN" % latest


class Notice:
    """Background checker. .get() gives the state shown on dashboards; .console() the text for console windows."""

    def __init__(self, version=VERSION, urls=None, every=CHECK_EVERY):
        self.version = version
        self.urls = urls if urls is not None else official_urls()
        self.every = every
        self.latest = version
        self.checked = 0
        self.reached = 0           # how many official servers answered at the last check
        self.lock = threading.Lock()
        self._started = False

    def check(self):
        found = [v for v in (_fetch_version(u) for u in self.urls) if v]
        with self.lock:
            best = self.version
            for v in found:
                if vtuple(v) > vtuple(best):
                    best = v
            self.latest = best
            self.checked = time.time()
            self.reached = len(found)
        return self.get()

    def start(self, on_change=None):
        """Check now and then every 10 minutes in the background. on_change(state) is called when the
        sign appears or goes away (used by the console programs to print it)."""
        if self._started:
            return self
        self._started = True

        def run():
            shown = None
            while True:
                st = self.check()
                if on_change and st["outdated"] != shown:
                    shown = st["outdated"]
                    try:
                        on_change(st)
                    except Exception:
                        pass
                elif on_change and st["outdated"]:
                    try:
                        on_change(st)           # keep reminding every 10 minutes while out of date
                    except Exception:
                        pass
                time.sleep(self.every)
        threading.Thread(target=run, daemon=True).start()
        return self

    def get(self):
        with self.lock:
            out = is_older(self.version, self.latest)
            return dict(version=self.version, latest=self.latest, outdated=out,
                        message=message(self.latest) if out else "",
                        detail=("You are running FIZZYCOIN v%s. Download v%s from %s and run it - "
                                "your wallet and chain carry over." % (self.version, self.latest, DOWNLOAD)) if out else "",
                        download=DOWNLOAD, checked=int(self.checked), reached=self.reached)

    def console(self):
        st = self.get()
        if not st["outdated"]:
            return ""
        line = "!" * 72
        return "\n".join(["", line, "!!  " + st["message"].center(64) + "  !!",
                          "!!  " + ("You are running v%s - please upgrade to v%s" % (self.version, self.latest)).center(64) + "  !!",
                          "!!  " + DOWNLOAD.center(64) + "  !!", line, ""])


_shared = None


def shared():
    """One checker per program."""
    global _shared
    if _shared is None:
        _shared = Notice()
    return _shared


def print_sign(st=None):
    """Console programs: print the big sign (when out of date) or a one-line all-clear after an upgrade."""
    txt = shared().console()
    if txt:
        print(txt, flush=True)
    elif st is not None and st.get("reached"):
        print("FIZZYCOIN v%s - this is the LATEST version." % shared().version, flush=True)


# The sign for web dashboards: one script, added to every FIZZY page. fzyUpgrade(state) shows or removes it.
BANNER_JS = r"""
<script>
function fzyUpgrade(u){
  var id="fzy-upgrade-sign", el=document.getElementById(id);
  if(!u||!u.outdated){ if(el){el.remove();document.body.style.paddingTop="";} return; }
  if(!el){
    el=document.createElement("div"); el.id=id;
    el.style.cssText="position:fixed;left:0;right:0;top:0;z-index:2147483647;padding:12px 16px;text-align:center;"+
      "font:800 18px/1.3 system-ui,Segoe UI,sans-serif;color:#1a0010;letter-spacing:1px;"+
      "background:repeating-linear-gradient(45deg,#ffd400 0 22px,#ff9f1c 22px 44px);"+
      "border-bottom:4px solid #ff3ea5;box-shadow:0 4px 24px #000a";
    document.body.appendChild(el);
    if(!document.getElementById(id+"-css")){var s=document.createElement("style");s.id=id+"-css";
      s.textContent="@keyframes fzyPulse{50%{filter:brightness(1.25)}}#"+id+"{animation:fzyPulse 1.2s infinite}";
      document.head.appendChild(s);}
  }
  var a=String(u.download||"").replace(/[<>"']/g,"");
  el.innerHTML="&#9888; "+String(u.message).replace(/[<>&]/g,"")+" &#9888;<div style='font-size:13px;font-weight:600;margin-top:4px'>"+
    String(u.detail).replace(/[<>&]/g,"").replace(a,"<a href='"+a+"' target='_blank' style='color:#1a0010'>"+a+"</a>")+"</div>";
  document.body.style.paddingTop=(el.offsetHeight+4)+"px";
}
function fzyUpgradePoll(p){var go=function(){fetch(p).then(function(r){return r.json()}).then(fzyUpgrade).catch(function(){})};go();setInterval(go,30000);}
</script>
"""
