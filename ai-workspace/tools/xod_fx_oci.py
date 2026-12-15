"""XOD §2105 | Read only. No installation, no browser, no CI/subprocess calls.
Default: show the two independent publisher pins. For a separately authorized
metadata stage only, --fetch gets two small public JSON documents from MCR.
No tag resolution, credentials, redirects, blob downloads or local mutation.
Offline mode takes the exact raw byte strings in index and manifest files.
Approval of a runtime is never an output of this program.
"""
import hashlib, json, re, ssl, sys, urllib.request
from pathlib import Path

REGISTRY = "https://mcr.microsoft.com/v2/playwright/manifests/"
CATALOG = "https://mcr.microsoft.com/en-us/product/playwright"
TAG = "v1.66.0-jammy"
INDEX = "sha256:41b22a30d6840075a1293dca2774c05b79d3fa3449459b3797c655e1c72f8904"
AMD64 = "sha256:450abbbcc3b15265e0b639598bc34f7c3a494a7c35856053f8f01f74dced1bfb"
I = "application/vnd.oci.image.index.v1+json"
M = "application/vnd.oci.image.manifest.v1+json"
C = "application/vnd.oci.image.config.v1+json"
LIMIT = 2 * 1024 * 1024

def require(ok, why):
    if not ok:
        raise ValueError(why)

def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate key")
    return obj

def parse(raw, digest, mime):
    require(0 < len(raw) <= LIMIT, "metadata size")
    require("sha256:" + hashlib.sha256(raw).hexdigest() == digest, "publisher pin mismatch")
    doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    require(doc["schemaVersion"] == 2 and doc["mediaType"] == mime, "wrong schema")
    return doc

def descriptor(obj):
    require(re.fullmatch("sha256:[0-9a-f]{64}", obj["digest"]) and
            type(obj["size"]) is int and obj["size"] > 0 and
            "urls" not in obj and "data" not in obj, "unusable descriptor")
    return {k:obj[k] for k in ("digest", "mediaType", "size")}

def target(raw):
    index = parse(raw, INDEX, I)
    candidates = [d for d in index["manifests"] if
                  d.get("platform", {}).get("os") == "linux" and
                  d.get("platform", {}).get("architecture") == "amd64"]
    require(len(candidates) == 1, "ambiguous Linux amd64 manifest")
    item = descriptor(candidates[0])
    require(item["mediaType"] == M and item["size"] <= LIMIT, "invalid manifest")
    return item

def verify(raw_index, raw_manifest):
    item = target(raw_index)
    require(item["size"] == len(raw_manifest), "manifest length mismatch")
    manifest = parse(raw_manifest, item["digest"], M)
    cfg = descriptor(manifest["config"])
    require(cfg["mediaType"] == C, "not OCI config")
    # MCR catalog labels the arch row by config media type. Determine which
    # actual authenticated descriptor the second pin identifies, never assume.
    hits = [k for k, v in (("manifest",item), ("config",cfg)) if v["digest"] == AMD64]
    require(len(hits) == 1, "independent amd64 row does not bind the selected manifest")
    layers = [descriptor(d) for d in manifest["layers"]]
    require(1 <= len(layers) <= 120 and all(
        d["mediaType"] in {"application/vnd.oci.image.layer.v1.tar" + suffix
                           for suffix in ("", "+gzip", "+zstd")} for d in layers),
        "unexpected layer list")
    return dict(stage="OCI_METADATA_ONLY", index=INDEX, amd64PinKind=hits[0],
                manifest=item, config=cfg, layers=layers,
                compressedLayerTotal=sum(d["size"] for d in layers),
                firefoxTreeChecked=False, dependencyClosure=False, allowedToLaunch=False)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def get(digest, mime):
    require(mime in (I, M) and re.fullmatch("sha256:[0-9a-f]{64}", digest), "metadata path")
    url = REGISTRY + digest
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(),
        urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    req = urllib.request.Request(url, headers={"Accept":mime,"Accept-Encoding":"identity"})
    with op.open(req, timeout=12) as r:
        require(r.status == 200 and r.geturl() == url and
                r.headers.get("Content-Encoding", "identity") == "identity", "response")
        return r.read(LIMIT+1)

def main(args):
    if not args:
        return dict(stage="PINS_ONLY", index=INDEX, amd64=AMD64, catalog=CATALOG,
                    tag=TAG, allowedToLaunch=False)
    if args == ["--fetch"]:
        index = get(INDEX, I)
        return verify(index, get(target(index)["digest"], M))
    require(len(args) == 3 and args[0] == "--offline", "expected --offline INDEX MANIFEST")
    files = [Path(x) for x in args[1:]]
    require(all(p.is_file() and not p.is_symlink() and p.stat().st_size <= LIMIT for p in files),
            "input must be ordinary small metadata files")
    return verify(*(p.read_bytes() for p in files))

if __name__ == "__main__":
    try:
        print(json.dumps(main(sys.argv[1:]), sort_keys=True))
    except Exception as e:
        print(json.dumps(dict(stage="HOLD", error=type(e).__name__,
             reason=str(e) if type(e) is ValueError else "unconfirmed metadata",
             allowedToLaunch=False)))
        sys.exit(1)
