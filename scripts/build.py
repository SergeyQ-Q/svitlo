#!/usr/bin/env python3
"""Builds .ics calendars of power outages for Dnipropetrovsk oblast (incl. Kryvyi Rih).

Sources (operator's own, no third-party mirrors):
  Yasno (DTEK's app, DnEM / ЦЕК): app.yasno.ua public API
  DTEK DnEM site: https://www.dtek-dnem.com.ua/ua/shutdowns (DisconSchedule.fact in page)
Outputs calendars into docs/ (served by GitHub Pages).
"""
import datetime as dt
import hashlib
import json
import html as htmlmod
import os
import re
import sys
import urllib.request
from zoneinfo import ZoneInfo

KYIV = ZoneInfo("Europe/Kyiv")
OUT = os.path.join(os.path.dirname(__file__), "..", "docs")
STATE = os.path.join(OUT, "state.json")
KEEP_DAYS = 7
SRC_INFO = {}
UA = {"User-Agent": "Mozilla/5.0 (svitlo-calendar)"}
BROWSER = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "uk-UA,uk;q=0.9,en;q=0.5",
}

DTEK_SITE = "https://www.dtek-dnem.com.ua/ua/shutdowns"
YASNO_REGIONS = "https://app.yasno.ua/api/blackout-service/public/shutdowns/addresses/v2/regions"
YASNO_PLANNED = "https://app.yasno.ua/api/blackout-service/public/shutdowns/regions/{r}/dsos/{d}/planned-outages"


def get_json(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.load(r)


def merge(intervals):
    """intervals: list of (start_min, end_min) within a day -> merged list"""
    out = []
    for s, e in sorted(intervals):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


def js_obj(page, name):
    m = re.search(re.escape(name) + r"\s*=\s*", page)
    if not m:
        return None
    return json.JSONDecoder().raw_decode(page[m.end():])[0]


def load_dtek_site():
    """Reads the schedule straight from the DTEK DnEM site."""
    req = urllib.request.Request(DTEK_SITE, headers=BROWSER)
    with urllib.request.urlopen(req, timeout=40) as r:
        page = r.read().decode("utf-8", "replace")
    fact = js_obj(page, "DisconSchedule.fact")
    if not fact:
        raise RuntimeError(f"no schedule in page ({len(page)} bytes): {page[:150]!r}")
    att = ""
    m = re.search(r'class="[^"]*m-attention__text[^"]*"[^>]*>(.*?)</div>', page, re.S)
    if m:
        att = htmlmod.unescape(re.sub(r"<[^>]+>", "\n", m.group(1)))
        att = "\n".join(x.strip() for x in att.splitlines() if x.strip())
    return {"fact": fact, "preset": js_obj(page, "DisconSchedule.preset") or {},
            "attention": {"text": att},
            "lastUpdated": dt.datetime.now(dt.timezone.utc).isoformat()}


def dtek_days():
    """-> {calendar_id: {date_iso: [[start,end,kind],...]}}, names"""
    d = load_dtek_site()
    global SRC_INFO
    SRC_INFO = {"update": d.get("fact", {}).get("update") or d.get("fact", {}).get("updateFact"),
                "fetched": d.get("lastUpdated"),
                "attention": (d.get("attention") or {}).get("text") or "",
                "today_has_fact": any(
                    dt.datetime.fromtimestamp(int(t), KYIV).date() == dt.datetime.now(KYIV).date()
                    for t in d.get("fact", {}).get("data", {}))}
    names = d.get("preset", {}).get("sch_names", {})
    res, labels = {}, {}
    for ts, groups in d.get("fact", {}).get("data", {}).items():
        day = dt.datetime.fromtimestamp(int(ts), KYIV).date().isoformat()
        for g, hours in groups.items():
            off, maybe = [], []
            for h, v in hours.items():
                h0 = (int(h) - 1) * 60
                if v == "no":
                    off.append((h0, h0 + 60))
                elif v == "first":
                    off.append((h0, h0 + 30))
                elif v == "second":
                    off.append((h0 + 30, h0 + 60))
                elif v == "maybe":
                    maybe.append((h0, h0 + 60))
                elif v == "mfirst":
                    maybe.append((h0, h0 + 30))
                elif v == "msecond":
                    maybe.append((h0 + 30, h0 + 60))
            num = g.replace("GPV", "")
            if num.startswith("100"):  # ЦЕК groups on DTEK site: GPV1003.1 -> ЦЕК 3.1
                cid = "dtek-cek-" + num[3:]
            else:
                cid = "dtek-" + num
            labels[cid] = "ДТЕК " + names.get(g, "Черга " + num) if not cid.startswith("dtek-cek") else names.get(g, cid) + " (сайт ДТЕК)"
            ev = [[s, e, "off"] for s, e in merge(off)] + [[s, e, "maybe"] for s, e in merge(maybe)]
            res.setdefault(cid, {})[day] = ev
    return res, labels


def yasno_days():
    res, labels = {}, {}
    regions = get_json(YASNO_REGIONS)
    for reg in regions:
        if "дніпр" not in json.dumps(reg, ensure_ascii=False).lower():
            continue
        for dso in reg.get("dsos", []):
            dname = dso.get("name", str(dso.get("id")))
            tag = "cek" if ("цек" in dname.lower() or "cek" in dname.lower() or "центральн" in dname.lower()) else "yasno-dnem"
            try:
                data = get_json(YASNO_PLANNED.format(r=reg["id"], d=dso["id"]))
            except Exception as e:  # noqa
                print("yasno dso fail", dname, e, file=sys.stderr)
                continue
            for group, gd in data.items():
                if not isinstance(gd, dict):
                    continue
                cid = f"{tag}-{group}"
                labels[cid] = ("ЦЕК черга " if tag == "cek" else "Yasno/ДнЕМ черга ") + group
                for key, day in gd.items():
                    if not isinstance(day, dict) or not day.get("date"):
                        continue
                    date = dt.datetime.fromisoformat(day["date"]).astimezone(KYIV).date().isoformat()
                    status = day.get("status")
                    STATUS.setdefault(cid, {})[date] = status
                    ev = []
                    if status in ("ScheduleApplies", "WaitingForSchedule", None):
                        for sl in day.get("slots", []):
                            if sl.get("type") == "Definite":
                                ev.append([sl["start"], sl["end"], "off" if status != "WaitingForSchedule" else "maybe"])
                    res.setdefault(cid, {})[date] = ev
    return res, labels


# Address calendars: queue is looked up in Yasno on every run, so if DTEK moves
# the house to another queue the calendar follows. File: docs/addr-<slug>.ics
# "group" is the queue written by hand; it is checked against Yasno on every run
# and a warning appears in the calendar if they differ or the address is not found.
ADDRESSES = [
    {"slug": "dim", "name": "Дім", "city": "Кривий Ріг", "street": "Університетський", "house": "10", "group": "8.1"},
    {"slug": "katerynivska", "name": "Катеринівська", "city": "Кривий Ріг", "street": "Катеринівська", "house": "4", "group": "4.1"},
]
YASNO_ADDR = "https://app.yasno.ua/api/blackout-service/public/shutdowns/addresses/v2/"


def addr_group(a, region=3, dso=301):
    """-> '8.1' for an address via Yasno address search."""
    from urllib.parse import urlencode

    def q(path, **kw):
        return get_json(YASNO_ADDR + path + "?" + urlencode({"regionId": region, "dsoId": dso, **kw}))

    def pick(items, want):
        want = want.lower()
        for it in items:  # only an exact match counts, no guessing
            if it["value"].lower().split(". ")[-1] == want:
                return it["id"]
        raise RuntimeError(f"'{want}' не знайдено, є: " + ", ".join(i["value"] for i in items[:8]))

    city = pick(q("cities", query=a["city"]), a["city"])
    street = pick(q("streets", cityId=city, query=a["street"]), a["street"])
    house = pick(q("houses", cityId=city, streetId=street, query=a["house"]), a["house"])
    g = q("group", cityId=city, streetId=street, houseId=house)
    return f'{g["group"]}.{g["subgroup"]}'


ADDR_WARN = {}  # calendar id -> warning text
STATUS = {}     # yasno calendar id -> {date: Yasno day status}
BASE = {}       # any calendar id -> yasno calendar id whose status applies
STATUS_TEXT = {
    "EmergencyShutdowns": "Екстрені відключення — графік не діє",
    "WaitingForSchedule": "Графік ще не опубліковано — години можуть змінитись",
}


def status_warning(cid, day):
    st = STATUS.get(BASE.get(cid, cid), {}).get(day)
    if st in (None, "ScheduleApplies"):
        return None
    return STATUS_TEXT.get(st, f"ДТЕК: {st} — графік може не діяти")
YASNO_OK = False
EMERG_WORDS = ("екстрен", "аварійн", "не діють", "не діє")


def notice_lines(cid, now, days):
    """All-day warning for every day where Yasno says the schedule does not apply
    (emergency outages, schedule not published yet, any other status)."""
    out = []
    for day in sorted(days):
        w = status_warning(cid, day)
        if not w:
            continue
        d = dt.date.fromisoformat(day)
        if d < dt.datetime.now(KYIV).date():
            continue
        title = "⚠️ " + w
        uid = hashlib.sha1(f"notice-{cid}-{day}-{title}".encode()).hexdigest()
        out += ["BEGIN:VEVENT", f"UID:{uid}@svitlo", f"DTSTAMP:{now}",
                f"DTSTART;VALUE=DATE:{d.strftime('%Y%m%d')}",
                f"DTEND;VALUE=DATE:{(d + dt.timedelta(days=1)).strftime('%Y%m%d')}",
                f"SUMMARY:{title}", "TRANSP:TRANSPARENT",
                "END:VEVENT"]
        if "Екстрен" in w or "ДТЕК:" in w:  # alert only for real problems, not "not published yet"
            out[-1:-1] = ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{title}",
                          "TRIGGER:PT0S", "END:VALARM"]
    return out


def fmt(date_iso, minutes):
    d = dt.date.fromisoformat(date_iso)
    t = dt.datetime(d.year, d.month, d.day, tzinfo=KYIV) + dt.timedelta(minutes=minutes)
    return t.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def ics(cid, label, days):
    now = "20261201T000000Z"  # constant so files change only when the schedule changes
    L = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//svitlo-calendar//UA",
        "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
        f"X-WR-CALNAME:Світло: {label}", "X-WR-TIMEZONE:Europe/Kyiv",
        "REFRESH-INTERVAL;VALUE=DURATION:PT10M", "X-PUBLISHED-TTL:PT10M",
    ]
    for day in sorted(days):
        for s, e, kind in days[day]:
            uid = hashlib.sha1(f"{cid}{day}{s}{e}{kind}".encode()).hexdigest()
            title = "🔴 Немає світла" if kind == "off" else "🟡 Можливе відключення"
            L += [
                "BEGIN:VEVENT", f"UID:{uid}@svitlo", f"DTSTAMP:{now}",
                f"DTSTART:{fmt(day, s)}", f"DTEND:{fmt(day, e)}",
                f"SUMMARY:{title}", f"DESCRIPTION:{label}\\nГрафік оператора від: {SRC_INFO.get('update') or '?'}", "TRANSP:TRANSPARENT",
                "BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:Через 15 хв відключення світла",
                "TRIGGER:-PT15M", "END:VALARM",
                "END:VEVENT",
            ]
    L += notice_lines(cid, now, days)
    if cid in ADDR_WARN:
        today = dt.datetime.now(KYIV).date().strftime("%Y%m%d")
        L += ["BEGIN:VEVENT", f"UID:addrwarn-{cid}-{today}@svitlo", f"DTSTAMP:{now}",
              f"DTSTART;VALUE=DATE:{today}", f"SUMMARY:⚠️ {ADDR_WARN[cid]}", "END:VEVENT"]
    fetched = SRC_INFO.get("fetched")
    if fetched:
        age = dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(fetched.replace("Z", "+00:00"))
        if age > dt.timedelta(hours=1):
            today = dt.datetime.now(KYIV).date().isoformat()
            L += ["BEGIN:VEVENT", f"UID:stale-{cid}@svitlo", f"DTSTAMP:{now}",
                  f"DTSTART;VALUE=DATE:{today.replace('-', '')}",
                  "SUMMARY:⚠️ Графік давно не оновлювався — перевір у ДТЕК/ЦЕК", "END:VEVENT"]
    L.append("END:VCALENDAR")
    return "\r\n".join(L) + "\r\n"


def ics_allday(cid, label, days):
    """One all-day event per day listing outage hours: no column split in Calendar."""
    now = "20261201T000000Z"
    L = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//svitlo-calendar//UA",
        "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
        f"X-WR-CALNAME:Світло (день): {label}", "X-WR-TIMEZONE:Europe/Kyiv",
        "REFRESH-INTERVAL;VALUE=DURATION:PT10M", "X-PUBLISHED-TTL:PT10M",
    ]
    hm = lambda m: f"{m // 60:02d}:{m % 60:02d}"
    for day in sorted(days):
        ev = sorted(days[day])
        off = [f"{hm(s)}–{hm(e)}" for s, e, k in ev if k == "off"]
        maybe = [f"{hm(s)}–{hm(e)}" for s, e, k in ev if k != "off"]
        warn = status_warning(cid, day)
        if not off and not maybe:
            title = ("⚠️ " + warn) if warn else "🟢 Без відключень"
        else:
            title = "🔴 " + ", ".join(off) if off else ""
            if maybe:
                title += (" · " if title else "") + "🟡 " + ", ".join(maybe)
        d = day.replace("-", "")
        nd = (dt.date.fromisoformat(day) + dt.timedelta(days=1)).strftime("%Y%m%d")
        uid = hashlib.sha1(f"{cid}-day-{day}".encode()).hexdigest()
        L += ["BEGIN:VEVENT", f"UID:{uid}@svitlo", f"DTSTAMP:{now}",
              f"DTSTART;VALUE=DATE:{d}", f"DTEND;VALUE=DATE:{nd}",
              f"SUMMARY:{title}", f"DESCRIPTION:{label}\\nГрафік оператора від: {SRC_INFO.get('update') or '?'}",
              "TRANSP:TRANSPARENT"]
        for s, e, k in ev:
            if k == "off":
                L += ["BEGIN:VALARM", "ACTION:DISPLAY",
                      f"DESCRIPTION:О {hm(s)} відключення світла (до {hm(e)})",
                      f"TRIGGER;VALUE=DATE-TIME:{fmt(day, s - 15)}", "END:VALARM"]
        L.append("END:VEVENT")
    L += notice_lines(cid, now, days)
    if cid in ADDR_WARN:
        today = dt.datetime.now(KYIV).date().strftime("%Y%m%d")
        L += ["BEGIN:VEVENT", f"UID:addrwarn-{cid}-{today}@svitlo", f"DTSTAMP:{now}",
              f"DTSTART;VALUE=DATE:{today}", f"SUMMARY:⚠️ {ADDR_WARN[cid]}", "END:VEVENT"]
    L.append("END:VCALENDAR")
    return "\r\n".join(L) + "\r\n"


def main():
    global YASNO_OK
    os.makedirs(OUT, exist_ok=True)
    state = {}
    if os.path.exists(STATE):
        state = json.load(open(STATE))
    cals, labels = state.get("cals", {}), state.get("labels", {})
    STATUS.update(state.get("status", {}))
    for src in (yasno_days,):  # DTEK site answers 403 to scripts; Yasno is DTEK's own API
        try:
            r, lb = src()
            if src is yasno_days and any(c.startswith("yasno-dnem-") for c in r):
                YASNO_OK = True
            labels.update(lb)
            for cid, days in r.items():
                cals.setdefault(cid, {}).update(days)
            print(src.__name__, "ok:", len(r), "calendars")
        except Exception as e:  # keep old data on failure
            print(src.__name__, "FAILED:", e, file=sys.stderr)
    # Yasno is DTEK's own app and gets new schedules first; the DTEK site
    # can lag behind. Prefer Yasno days for DTEK queues.
    fresh = 0
    for cid in list(cals):
        if not cid.startswith("yasno-dnem-"):
            continue
        tgt = "dtek-" + cid[len("yasno-dnem-"):]
        for day, ev in cals[cid].items():
            have = cals.setdefault(tgt, {}).get(day)
            if any(k == "maybe" for _, _, k in ev) and have:
                continue  # Yasno has no real schedule for that day yet
            if have != ev:
                fresh += 1
            cals[tgt][day] = ev
    if YASNO_OK:
        SRC_INFO["fetched"] = None  # data is fresh via Yasno, no stale warning
        SRC_INFO["update"] = "Yasno, " + dt.datetime.now(KYIV).strftime("%d.%m %H:%M")
    print("yasno overrides for dtek:", fresh)
    for c in list(cals):
        if c.startswith("dtek-") and not c.startswith("dtek-cek"):
            BASE[c] = "yasno-dnem-" + c[5:]
    groups = state.get("addr_groups", {})
    for a in ADDRESSES:
        cid = "addr-" + a["slug"]
        manual = a.get("group")
        try:
            groups[a["slug"]] = addr_group(a)
            if manual and groups[a["slug"]] != manual:
                ADDR_WARN[cid] = f"Черга не збігається: вписано {manual}, а по адресі {groups[a['slug']]}"
        except Exception as e:  # keep last known queue
            ADDR_WARN[cid] = f"Не вдалося перевірити адресу: {e}"
            print("address lookup failed", a["slug"], e, file=sys.stderr)
        g = groups.get(a["slug"]) or manual
        if cid in ADDR_WARN:
            print("ADDRESS CHECK:", a["slug"], ADDR_WARN[cid], file=sys.stderr)
        if g and ("dtek-" + g) in cals:
            cals[cid] = dict(cals["dtek-" + g])
            BASE[cid] = "yasno-dnem-" + g
            labels[cid] = f'{a["name"]} ({a["street"]} {a["house"]}) · черга {g}'
            print("address", a["slug"], "-> queue", g)
    cutoff = (dt.datetime.now(KYIV).date() - dt.timedelta(days=KEEP_DAYS)).isoformat()
    for cid in cals:
        cals[cid] = {d: v for d, v in cals[cid].items() if d >= cutoff}
    for cid, days in cals.items():
        with open(os.path.join(OUT, cid + ".ics"), "w", encoding="utf-8", newline="") as f:
            f.write(ics(cid, labels.get(cid, cid), days))
        with open(os.path.join(OUT, cid + "-day.ics"), "w", encoding="utf-8", newline="") as f:
            f.write(ics_allday(cid, labels.get(cid, cid), days))
    json.dump({"cals": cals, "labels": labels, "addr_groups": groups, "status": STATUS}, open(STATE, "w"), ensure_ascii=False, indent=0, sort_keys=True)
    # index page
    items = "".join(
        f'<li><b>{labels.get(c, c)}</b><br><a href="{c}.ics">{c}.ics</a></li>'
        for c in sorted(cals, key=lambda x: (x.split("-")[0], [int(p) if p.isdigit() else 0 for p in x.split("-")[-1].split(".")]))
    )
    html = f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width">
<title>Графіки відключень — календарі</title>
<style>body{{font:16px system-ui;max-width:640px;margin:2em auto;padding:0 1em}}li{{margin:.6em 0}}</style>
<h1>Календарі відключень (Дніпропетровщина, Кривий Ріг)</h1>
<p>Скопіюй посилання своєї черги й додай у Календар → Додати календар-підписку.</p><ul>{items}</ul>"""
    open(os.path.join(OUT, "index.html"), "w", encoding="utf-8").write(html)


if __name__ == "__main__":
    main()

