"""Offline L1 comparison. No launch, extraction, grant, network or mutation.
python3 -I -B review_r8_supply.py N15-02.zip B8.zip FIVE.zip
Optional new review (one JSON, <=1 MiB via stdin): append --review INDEPENDENT_SHA256.
This is a detached, stricter intake for B8 only. The previous B2 filter stays intact.
The optional pin must have an independent source. Never compute it from the submitted JSON.
All outcomes are HOLD (exit 2). No referenced binary, record, deadline or authority is certified.
"""
import ast
import hashlib
import io
import json
import sys
import time
import types
import zipfile
from pathlib import Path

SUPPLY = "0662044cc1eda1094d6ea54027edddb1d0d87519bc8fdb10df56840153814f04"
CHECK = "52e43ffb78321a506c4052bf8e524ff438c52c61fb755a29ef03e1793a144519"
B8 = "5c5243b0fa9dd1500d0799eac65bc83ade97e8f45c7a68ccd22d2ae4a03b29ed"
FIVE = "e5602921f8ff24060c2896855a1353f21b70c5d7b3c3d38a142af4a1e19f0975"
B2 = "f6b5cf351667e2f7591d14b46facfd7bff827f62527a10c215010346e442b239"
NO = {"status":"HOLD", "accepted":False, "allowedToLaunch":False,
      "authorityVerified":False, "binaryBytesRead":False, "providerExecuted":False}

def sha(b):
    return hashlib.sha256(b).hexdigest()

def check(ok, code):
    if not ok:
        raise ValueError(code)

def packet(name, pin):
    p = Path(name)
    check(p.is_file() and not p.is_symlink() and p.stat().st_size <= 6_000_000, "packet file")
    b = p.read_bytes()
    check(sha(b) == pin, "wrong packet")
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        names = z.namelist()
        check(len(set(names)) == len(names) and z.testzip() is None, "archive integrity")
        manifest = [line.split(None, 1) for line in z.read("SHA256SUMS").decode().splitlines()]
        check(len(manifest)+1 == len(names) and
              {n for _,n in manifest} == set(names)-{"SHA256SUMS"}, "incomplete manifest")
        d = {n:z.read(n) for _,n in manifest}
        check(all(sha(d[n]) == h for h,n in manifest), "member hash")
        return d

def original(src):
    # Only the exact reviewed stock inventory functions. No app/controller code is imported.
    check(sha(src) == CHECK, "inventory source")
    m = types.ModuleType("n15_02_offline_stock")
    exec(compile(src, "<pinned N15-02 inventory>", "exec"), m.__dict__)
    check(m.CANDIDATE == B2, "unexpected prior candidate")
    return m

def order(raw):
    c, n, r = (json.loads(raw[k]) for k in ("capture","native","receipt"))
    ids = [v["id"] for k in ("objects","connectors")
           for pg in c["boards"]["board-A"]["pages"] for v in pg["response"][k]]
    items = n["board"]["items"]
    check(len(ids) == len(set(ids)) == 7 and
          ids == [x["wo"] for x in items] == [x["source_id"] for x in r["expected"]],
          "object/link order")
    check(len({x["id"] for x in items}) == 7 and
          all(a["id"]==b["target_id"] and type(a["locked"]) is bool and a["locked"] is b["locked"]
              for a,b in zip(items,r["expected"])), "target ID or lock")
    return ids

def inspect(paths, review=None, pin=None):
    supply,b8,five = (packet(n,h) for n,h in zip(paths,(SUPPLY,B8,FIVE)))
    inv = original(supply["supply.py"])
    manifest = json.loads(b8["manifest.json"])
    check(manifest["parent_B2"] == B2 and manifest["inputs"]["wave"] == inv.WAVE and
          manifest["launch_authorized"] is False and manifest["gate"]=="HOLD", "detached origin")
    cur = manifest["current"]
    check(sha(b8["source/app.zip"]) == cur["app"] and sha(b8["mixed_entry.py"]) == cur["entry"],
          "exact app and entry")
    tree = ast.parse(b8["mixed_entry.py"], feature_version=(3,10))
    keys = [ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign) and
            isinstance(n.targets[0],ast.Name) and n.targets[0].id=="TRANSFER_KEYS"]
    check(keys == [inv.STREAMS], "R8 interface")
    raw = {k:five[k+".json"] for k in inv.STREAMS}
    check(five["SYNTHETIC-7.holst.json"] == raw["native"], "native alias")
    assets = inv.verify_three(raw)
    inv.linked(raw)
    ids = order(raw)
    exact = {k:v.decode("utf-8") for k,v in raw.items()}
    probe = dict(inv.template(),candidate=B8,streams=exact)
    missing = inv.review(probe,None,0)["gaps"]
    check("E.CANDIDATE_SLOT" in missing, "expected old filter refusal")
    out = dict(NO, scope="offline B8 + exact synthetic FIVE only", candidate=B8, app=cur["app"],
               inventory=SUPPLY, previousCandidate=B2, previousFilterRefusal="E.CANDIDATE_SLOT",
               five=FIVE, streamHashes={k:sha(v) for k,v in raw.items()},
               assets=len(assets), orderedIds=ids, previousMissingC=[v for v in missing if v.startswith("C.")],
               newReview="NOT_SUPPLIED", externalEvidence="NOT_VERIFIED")
    if review is not None:
        check(0 < len(review) <= 2**20 and inv.pin(pin), "review input")
        d = inv.parse(review)
        check(type(d) is dict and d.get("candidate")==B8 and d.get("streams")==exact,
              "review requires exact B8 and original FIVE byte strings")
        check(B2 not in inv.canon(d).decode("ascii"), "no B2 reference")
        # Fresh independent pin over this exact B8 intake. No B2 submission or re-signing.
        # Only change the candidate constant for a detached invocation; keep the stock module.
        env = dict(vars(inv), CANDIDATE=B8)
        derivative = types.FunctionType(inv.review.__code__, env)
        result = derivative(d,pin,time.time_ns()//1_000_000)
        check(inv.CANDIDATE == B2 and all(result[k] is False for k in NO if k!="status"), "gate")
        out["newReview"] = result["status"]
        out["newReviewGaps"] = result["gaps"]
    return out

if __name__ == "__main__":
    a = sys.argv[1:]
    try:
        check(len(a)==3 or len(a)==5 and a[3]=="--review", "usage")
        report = inspect(a[:3],sys.stdin.buffer.read(2**20+1),a[4]) if len(a)==5 else inspect(a)
    except Exception as exc:
        report = dict(NO, error=type(exc).__name__, scope="invalid or unbound inputs")
    print(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2))
    sys.exit(2)
