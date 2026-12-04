import json, urllib.request, urllib.parse
B = "https://app.yasno.ua/api/blackout-service/public/shutdowns/addresses/v2/"
def get(path, **q):
    q = {"regionId": 3, "dsoId": 301, "cityId": 10, **q}
    with urllib.request.urlopen(urllib.request.Request(B + path + "?" + urllib.parse.urlencode(q), headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as r:
        return json.load(r)
for qs in ("Катерин", "Котерин", "Катеринів"):
    st = get("streets", query=qs)
    print("STREETS", qs, st)
    for s in st[:5]:
        hs = get("houses", streetId=s["id"], query="4")
        print("  HOUSES", s["value"], hs[:8])
        for h in hs:
            if h["value"] == "4":
                print("  GROUP", s["value"], "4 ->", get("group", streetId=s["id"], houseId=h["id"]))
