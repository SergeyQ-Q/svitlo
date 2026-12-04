import json, urllib.request, urllib.parse
B = "https://app.yasno.ua/api/blackout-service/public/shutdowns/addresses/v2/"
UA = {"User-Agent": "Mozilla/5.0"}
def get(path, **q):
    url = B + path + ("?" + urllib.parse.urlencode(q) if q else "")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
            t = r.read().decode()
        print("OK", path, q, "\n", t[:800], "\n")
        return json.loads(t)
    except Exception as e:
        print("ERR", path, q, e, getattr(e, "read", lambda: b"")()[:250])
r, d = 3, 301
c = get("cities", regionId=r, dsoId=d, query="Кривий")
cid = c[0]["id"] if isinstance(c, list) and c else None
s = get("streets", regionId=r, dsoId=d, cityId=cid, query="Університетський")
sid = s[0]["id"] if isinstance(s, list) and s else 4430
h = get("houses", regionId=r, dsoId=d, cityId=cid, streetId=sid, query="10")
hid = h[0]["id"] if isinstance(h, list) and h else 174618
for path in ("group", "groups", "house-group", "address-group"):
    get(path, regionId=r, dsoId=d, cityId=cid, streetId=sid, houseId=hid)
