import json, urllib.request, urllib.parse
B = "https://app.yasno.ua/api/blackout-service/public/shutdowns/addresses/v2/"
UA = {"User-Agent": "Mozilla/5.0"}
def get(path, **q):
    url = B + path + ("?" + urllib.parse.urlencode(q) if q else "")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
            t = r.read().decode()
        print("OK", url, "\n", t[:1500], "\n")
        return json.loads(t)
    except Exception as e:
        print("ERR", url, e, getattr(e, "read", lambda: b"")()[:300])
regs = get("regions") or []
for reg in regs:
    if "дніпр" not in json.dumps(reg, ensure_ascii=False).lower():
        continue
    for dso in reg.get("dsos", []):
        r, d = reg["id"], dso["id"]
        for q in ("Університетський", "Університ", "Кривий Ріг"):
            s = get("streets", regionId=r, dsoId=d, query=q)
            if isinstance(s, list) and s:
                st = s[0]
                h = get("houses", regionId=r, dsoId=d, streetId=st.get("id"), query="10")
                if isinstance(h, list) and h:
                    get("group", regionId=r, dsoId=d, streetId=st.get("id"), houseId=h[0].get("id"))
                break
