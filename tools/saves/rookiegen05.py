"""CPU-generated rookies from the game's own rookie tables (assets/data/database/rookie.big). Nothing is written to a
save: this makes players and lists them as a CSV to check.

  python rookiegen05.py ROOKIE_BIG SAVE_FOLDER [--count 200] [--seed 1] [--out rookies.csv] [--settings FILE]
  python rookiegen05.py ROOKIE_BIG SAVE_FOLDER --count 1 --position SS --stars 4 --age 19 --ethnicity latin
                        [--first A --last B] [--body 1]
  python rookiegen05.py ROOKIE_BIG SAVE_FOLDER --write-settings rookie_settings.json

The dynasty save gives what rookie.big has no table for: how often each handedness and pitch is, and the spread of
the other ratings by position and star level. It's read at run time: nothing from the game's files is kept here.

Assumed, not yet checked in the game:
  * platepit.csv is a pitcher's plate discipline
  * buntgen.csv's power column: 1 a strong hitter, 3 a weak one
  * hczone.csv's Low / Medium / High contact: under 40, under 65, the rest
  * pitches other than the fastball are its mph less "pitch_mph_drop"

A save's pitch velocity is mph itself (the database's fastball velocity is the save's for 1380 of 1381 pitchers).
Control and movement are rolled for each pitch on its own (control.csv / movement.csv); "movement" is the average
of the pitches besides the fastball, whose movement isn't written.

Batting stances and pitching deliveries are drawn by tier (common, uncommon, rare, never): the generic ones are common
and the signature ones uncommon unless the settings say otherwise. A rookie_settings.json in the game's folder is read
by the Launcher and by the command line (--settings wins over it).
"""
import argparse
import collections
import csv
import datetime
import json
import os
import random
import struct
import sys

import editor05 as E

ETHNICITIES = ("caucasian", "african", "latin", "asian")
RIGHT_THROWERS = ("C", "2B", "3B", "SS")  # (they only ever throw right-handed)
PITCHERS = ("SP", "RP")
GROUP = {"C": "3BC", "3B": "3BC", "2B": "2BSSCF", "SS": "2BSSCF", "CF": "2BSSCF", "1B": "1B", "LF": "LF", "RF": "RF",
         "SP": "P", "RP": "P"}
FROM_SAVE = ("speed", "range", "arm", "accuracy", "stealing")  # (no table: drawn from the save's players)

# the data files: beside this file, or in the Launcher exe, where they're bundled
HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
# details no table has: drawn from the save's players
LOOKS = ("bat_colour", "glove_colour", "batting_gloves", "wristband", "elbow_guard", "shin_guard", "socks",
         "catcher_mask")
APPROACH = tuple(f"{a}_{p}_{h}" for h in "RL" for a in ("chase", "take", "miss") for p in ("fb", "slow", "hard"))
BODY_TYPES = ("Lean", "Average", "Heavy")  # (body 0-2: the names are ours)

DEFAULTS = {
    # where Asian players come from: their first and last names go together (rookie_asian_names.json)
    "asian_countries": {"japanese": 60, "korean": 25, "chinese": 15},
    # how often each batting stance or pitching delivery of a tier is drawn, next to one of another
    "animation_tiers": {"common": 100, "uncommon": 1, "rare": 0.25, "never": 0},
    # {number: tier} where it isn't the default one (a key may carry its name: "9 Sosa, Sammy")
    "stances": {},
    "deliveries": {},
    # how many points better a hitter's contact and power are against the other hand's pitchers than his own side's
    # (switch hitters: none). The 2005 players': right-handers about 2, left-handers about 5
    "platoon_gap": {"contact": 6, "power": 6},
    "age": {"18": 12, "19": 28, "20": 12, "21": 28, "22": 14, "23": 6},
    # "bats/throws": weight, by position; a position left out is counted from the save
    "handedness": {},
    # over the handedness above: hitters' batting side {"R": , "L": , "S": }, the percent of left-handed throwers
    # among pitchers and among fielders who can throw left (1B and the outfield); None: as the save's
    "bats_mix": None,
    "pitchers_throw_left": None,
    "fielders_throw_left": None,
    # {ethnicity: weight}; None: as rookie.big's ethnic.csv
    "ethnicity": None,
    # by ethnicity, the weights of values 0, 1, 2 ...
    "hair_colour": {"caucasian": [40, 8, 14, 10, 14, 14], "african": [95, 5], "latin": [80, 8, 6, 2, 2, 2],
                    "asian": [96, 4]},
    "facial_hair": {e: [60, 5, 4, 4, 4, 15, 6, 2] for e in ETHNICITIES},
    "pitch_mph_drop": {"1": 9, "2": 13, "3": 24, "4": 12, "5": 2, "6": 7, "7": 6, "8": 2, "9": 4, "10": 10, "11": 9,
                       "12": 12, "13": 18, "14": 10},
}

# the game's batting stances and pitching deliveries by number ("used by": the database's players with one whose
# name isn't known). Stances 0-6 and deliveries 0-9 are unnamed
STANCES = ("Generic", "Bent", "Crouched", "Upright", "Open", "High", "Closed", "Jones, Andruw", "Ramirez, Manny",
    "Sosa, Sammy", "Ordonez, Magglio", "Thome, Jim", "Guerrero, Vladimir", "Piazza, Mike", "Ichiro", "Giambi, Jason",
    "Garciaparra, Nomar", "Griffey Jr., Ken", "Gonzalez, Luis", "Sheffield, Gary", "Bagwell, Jeff",
    "Rodriguez, Alex", "Jeter, Derek", "Batista, Tony", "Beltre, Adrian", "Everett, Carl", "Ortiz, David",
    "Martinez, Edgar", "Williams, Bernie", "Durham, Ray", "used by Brad Fullmer", "used by Larry Walker",
    "used by Craig Counsell", "used by Julio Franco", "used by Fernando Vina", "used by Soriano, Renteria",
    "used by Berkman, Boone", "used by Casey, Giles", "used by Delgado, Womack", "used by Moises Alou",
    "used by Crawford, Figgins", "used by Ruben Sierra", "used by Posada, Burnitz", "used by Chipper Jones",
    "used by Frank Thomas", "used by Damon, Green", "used by Catalanotto, Juan Gonzalez", "used by Floyd, Hunter",
    "used by Matsui, Rowand", "used by Helton, Crede", "used by Abreu, Giles", "used by Glaus, Patterson",
    "used by Pujols, Wells", "Ruth, Babe", "Gehrig, Lou", "Jackson, Reggie", "Morgan, Joe", "Carew, Rod", "Cobb, Ty",
    "Berra, Yogi", "Wagner, Honus", "used by Leonard, J. Robinson", "Reese, Pee Wee", "used by Slaughter, Yount",
    "Matsui, Kazuo", "Chavez, Eric")
DELIVERIES = ("Generic 0", "Generic 1", "Generic 2", "Generic 3", "Generic 4", "Generic 5", "Generic 6", "Generic 7",
    "Generic 8", "Generic 9", "used by R. Johnson, Francis", "Nomo, Hideo", "Ishii, Kazuhisa",
    "used by Maddux, Peavy", "Brown, Kevin", "used by P. Martinez, Cruz", "Kim, Byung-Hyun", "Schmidt, Jason",
    "Nelson, Jeff", "Hasegawa, Shigetoshi", "Hernandez, Orlando", "Park, Chan Ho", "Mussina, Mike",
    "used by Wakefield, Niekro", "Nen, Robb", "used by Colon, Lowe", "Weber, Ben", "used by Ohka, Otsuka",
    "used by Clemens, Smoltz", "used by Pettitte, Chacin", "Rivera, Mariano", "Wells, David", "Schilling, Curt",
    "Glavine, Tom", "Willis, Dontrelle", "Gagne, Eric", "Halladay, Roy", "Seo, Jae Weong", "Zito, Barry",
    "used by Mulder, Bedard", "Morris, Matt", "Moyer, Jamie", "Hoffman, Trevor", "Redman, Mark", "Perez, Oliver",
    "Prior, Mark", "Johnson, Walter", "Marichal, Juan", "Ryan, Nolan", "Paige, Satchel", "Gibson, Bob",
    "used by Fingers, Hunter", "Seaver, Tom", "used by Wilhelm, Young", "used by Perry, Roberts",
    "used by Feller, Spahn", "Hudson, Tim", "Foulke, Keith", "used by Oswalt, Arroyo")
# (setting, names, the generic ones: common by default. Deliveries 3 and 4 are left out: 8 players and 1 have them)
ANIMATIONS = {"stance": ("stances", STANCES, (0, 1, 2, 3, 4, 5)),
              "delivery": ("deliveries", DELIVERIES, (0, 1, 2, 5, 6, 7, 8, 9))}


class GeneratorError(Exception):
    pass


# ---- rookie.big ---------------------------------------------------------------------------------------------------
def _unpack(d):
    """EA RefPack, or the bytes as they are"""
    if len(d) < 6 or d[1] != 0xFB:
        return d
    p = 2 + (3 if d[0] & 1 else 0)
    size = int.from_bytes(d[p:p + 3], "big")
    p += 3
    out = bytearray()
    while p < len(d):
        a = d[p]
        back = length = 0
        if a < 0x80:
            b = d[p + 1]
            p += 2
            n, back, length = a & 3, ((a & 0x60) << 3) + b + 1, ((a & 0x1C) >> 2) + 3
        elif a < 0xC0:
            b, c = d[p + 1], d[p + 2]
            p += 3
            n, back, length = b >> 6, ((b & 0x3F) << 8) + c + 1, (a & 0x3F) + 4
        elif a < 0xE0:
            b, c, x = d[p + 1], d[p + 2], d[p + 3]
            p += 4
            n, back, length = a & 3, ((a & 0x10) << 12) + (b << 8) + c + 1, ((a & 0x0C) << 6) + x + 5
        else:
            p += 1
            n = ((a & 0x1F) << 2) + 4 if a < 0xFC else a & 3
        out += d[p:p + n]
        p += n
        for _ in range(length):
            out.append(out[-back])
        if a >= 0xFC:
            break
    if len(out) != size:
        raise GeneratorError("an entry in rookie.big didn't unpack")
    return bytes(out)


def read_tables(path):
    """{entry name: rows of fields}, blank rows left out"""
    with open(path, "rb") as f:
        d = f.read()
    if d[:4] != b"BIGF":
        raise GeneratorError(f"{path} isn't a .big file")
    out, p = {}, 16
    for _ in range(struct.unpack_from(">I", d, 8)[0]):
        at, size = struct.unpack_from(">II", d, p)
        end = d.index(0, p + 8)
        name = d[p + 8:end].decode("latin-1").lower()
        p = end + 1
        rows = csv.reader(_unpack(d[at:at + size]).decode("latin-1").splitlines())
        out[name] = [[x.strip() for x in r] for r in rows if any(x.strip() for x in r)]
    return out


def _num(s):
    return float(s.rstrip("%") or 0)


def _pick(rng, weights):
    """a key of {key: weight}"""
    keys = [k for k, w in weights.items() if w > 0]
    if not keys:
        raise GeneratorError("a table row or setting has no chance above 0")
    return rng.choices(keys, [weights[k] for k in keys])[0]


def _band(rng, header, row, skip):
    """a value from a row of chances under "95-99" (or single number) columns"""
    lo_hi = _pick(rng, {h: _num(v) for h, v in zip(header[skip:], row[skip:]) if h})
    a = [int(x) for x in lo_hi.split("-")]
    return rng.randint(a[0], a[-1])


def animation_tiers(settings, what):
    """{number: tier} of every stance or delivery ("stance" or "delivery"): the settings' over the defaults"""
    key, names, generic = ANIMATIONS[what]
    out = {i: "common" if i in generic else "uncommon" for i in range(len(names))}
    for k, tier in (settings.get(key) or {}).items():
        number = str(k).split()
        if not number or not number[0].isdigit() or int(number[0]) not in out:
            raise GeneratorError(f"{key}: no number {k!r} (0 to {len(names) - 1})")
        if tier not in {**DEFAULTS["animation_tiers"], **settings.get("animation_tiers", {})}:
            raise GeneratorError(f"{key}: no tier {tier!r} ({', '.join(DEFAULTS['animation_tiers'])})")
        out[int(number[0])] = tier
    return out


# ---- the save's frequencies ---------------------------------------------------------------------------------------
def read_save(save):
    """save: a save's folder, or an open Editor"""
    ed = E.Editor(save) if isinstance(save, str) else save
    hand = collections.defaultdict(collections.Counter)
    rates = collections.defaultdict(list)
    count = collections.defaultdict(collections.Counter)
    kinds = collections.defaultdict(collections.Counter)
    look = collections.defaultdict(collections.Counter)
    for k in ed.save["names"]:
        try:
            pos = E.PRIMARY[ed.positions(k)[0]]
            info, det, rat = ed.info(k), ed.details(k), ed.ratings(k)
        except (E.EditError, KeyError, IndexError):
            continue
        if not ed.name(k).strip() or ed.name(k).startswith("Default"):
            continue
        hand[pos][f"{E.BATS[info['bats']]}/{E.THROWS[info['throws']]}"] += 1
        star = det.get("starpower", 0) + 1
        for n in FROM_SAVE:
            rates[n, GROUP[pos], star].append(rat[n])
            rates[n, GROUP[pos], 0].append(rat[n])
        for n in ("stance", "swing", "delivery") + LOOKS + APPROACH:
            if n in det:
                look[n][det[n]] += 1
        if pos in PITCHERS:
            p = ed.pitches(k)
            if p:
                have = [x for x in p["pitches"] if x]
                count[pos][len(have)] += 1
                kinds[pos].update(x["kind"] for x in have)
    shapes = collections.defaultdict(collections.Counter)  # {(pitch kind, throwing hand): {trajectory: pitchers}}
    for k in ed.save["names"]:
        try:
            p = ed.pitches(k)
            if not p:
                continue
            v, arm = ed._bits(k)[1], E.THROWS[ed.info(k)["throws"]]
        except (E.EditError, KeyError, IndexError):
            continue
        for (at, _), x in zip(E.SLOTS, p["pitches"]):
            shape = (v >> (at + 4)) & 7
            if x and shape:
                shapes[x["kind"], arm][shape] += 1
                shapes[x["kind"], None][shape] += 1
    names = set(ed.save["names"].values())
    return dict(hand=hand, rates=rates, count=count, kinds=kinds, shapes=shapes, look=look, names=names)


class Generator:
    def __init__(self, tables, save, last_names=None, settings=None, seed=None, first_names=None, countries=None):
        """last_names: {ethnicity: set}, names the game lacks among them; a name of the game's in neither latin nor
        asian is caucasian"""
        self.t, self.save = tables, save
        self.s = {**DEFAULTS, **(settings or {})}
        self.rng = random.Random(seed)
        self.s["animation_tiers"] = {**DEFAULTS["animation_tiers"], **self.s["animation_tiers"]}
        self.animations = {what: {i: self.s["animation_tiers"][t] for i, t in animation_tiers(self.s, what).items()}
                           for what in ANIMATIONS}
        self.countries = countries or {}
        self.used = set(save["names"])
        rows = tables["names.csv"][1:]
        firsts = sorted({r[0] for r in rows})
        # first_names: {ethnicity: set}; without it any first name goes with anyone
        self.firsts = {e: sorted(first_names.get(e, set())) if first_names else firsts for e in ETHNICITIES}
        lasts = sorted({r[1] for r in rows})
        sets = last_names or {}
        other = sets.get("latin", set()) | sets.get("asian", set())
        self.lasts = {e: sorted(sets.get(e, set())) for e in ETHNICITIES}
        self.lasts["caucasian"] = sorted({n for n in lasts if n not in other} | sets.get("caucasian", set()))
        # (a save has room for 11 letters of a first name and 15 of a last)
        fits = lambda names, most: [n for n in names if len(n) <= most]
        self.firsts = {e: fits(v, 11) for e, v in self.firsts.items()}
        self.lasts = {e: fits(v, 15) for e, v in self.lasts.items()}
        self.countries = {c: dict(first=fits(v["first"], 11), last=fits(v["last"], 15))
                          for c, v in self.countries.items()}

    def _row(self, table, **want):
        head = [h.lower() for h in self.t[table][0]]
        for r in self.t[table][1:]:
            if all(r[head.index(k)].lower() == str(v).lower() for k, v in want.items()):
                return self.t[table][0], r
        raise GeneratorError(f"{table}: no row for {want}")

    def _rating(self, table, skip=2, **want):
        head, row = self._row(table, **want)
        return _band(self.rng, head, row, skip)

    def _from_save(self, name, group, star):
        pool = self.save["rates"].get((name, group, star), [])
        if len(pool) < 15:
            pool = self.save["rates"][name, group, 0]
        return self.rng.choice(pool)

    def player(self, position=None, stars=None, age=None, ethnicity=None, body=None, first=None, last=None):
        """one rookie; what's left None the game's tables (or the settings) decide"""
        rng, t = self.rng, self.t
        head = t["star.csv"][0]
        star_rows = {r[0]: r for r in t["star.csv"][1:]}
        pos = position or _pick(rng, {p: float(r[1]) for p, r in star_rows.items()})
        if pos not in GROUP:
            raise GeneratorError(f"no position {pos}")
        star = stars or int(_pick(rng, {h: float(v) for h, v in zip(head[2:], star_rows[pos][2:])}))
        if not 1 <= star <= 5:
            raise GeneratorError("stars are 1 to 5")
        pit, group = pos in PITCHERS, GROUP[pos]
        age = age or int(_pick(rng, self.s["age"]))

        looks = [r for r in t["ethnic.csv"][1:]]
        fix = lambda e: "caucasian" if e == "cuacasian" else e  # (as ethnic.csv's first row spells it)
        if not ethnicity and self.s["ethnicity"]:
            ethnicity = _pick(rng, self.s["ethnicity"])
        if ethnicity:
            looks = [r for r in looks if fix(r[3]) == ethnicity]
        i = _pick(rng, {n: _num(r[2]) for n, r in enumerate(looks)})
        skin, face_head, eth = int(looks[i][0]), int(looks[i][1]), fix(looks[i][3])
        firsts, lasts, country = self.firsts[eth], self.lasts[eth], ""
        if eth == "asian" and self.countries:
            country = _pick(rng, {c: self.s["asian_countries"].get(c, 0) for c in self.countries})
            firsts, lasts = self.countries[country]["first"], self.countries[country]["last"]
        if not last and not lasts:
            raise GeneratorError(f"no last names for {eth}")
        if not first and not firsts:
            raise GeneratorError(f"no first names for {eth}")
        for _ in range(200):
            fn, ln = first or rng.choice(firsts), last or rng.choice(lasts)
            if f"{fn} {ln}" not in self.used or (first and last):
                break
        self.used.add(f"{fn} {ln}")

        weights = self.s["handedness"].get(pos) or self.save["hand"][pos]
        if pos in RIGHT_THROWERS:
            weights = {k: w for k, w in weights.items() if k.endswith("/R")} or {"R/R": 1}
        bats, throws = _pick(rng, weights).split("/")
        if self.s["bats_mix"] and not pit:
            bats = _pick(rng, self.s["bats_mix"])
        left = self.s["pitchers_throw_left" if pit else "fielders_throw_left"]
        if left is not None and pos not in RIGHT_THROWERS:
            throws = "L" if rng.random() * 100 < left else "R"

        heights = t["height.csv"][1:]
        h = _pick(rng, {int(r[1]): _num(r[0]) for r in heights})
        kind = next(r[2] for r in heights if int(r[1]) == h)
        wh = t["weight.csv"][0]
        w = _pick(rng, {int(r[0]): _num(r[wh.index(kind)]) for r in t["weight.csv"][1:]})
        bh, brow = t["body.csv"][0], next(r for r in t["body.csv"][1:] if int(r[0]) == w)
        if body is None:
            body = int(brow[bh.index(str(h))])

        sec = t["secpos.csv"]
        second = _pick(rng, {r[0]: _num(r[sec[0].index(pos)]) for r in sec[1:]})

        p = dict(first=fn, last=ln, position=pos, second=second, stars=star, age=age, ethnicity=eth, country=country,
                 bats=bats,
                 throws=throws, height=h, weight=w, body=body, skin=skin, face=901 + face_head,
                 hair=int(_pick(rng, {r[0]: _num(r[t["hair.csv"][0].index(eth)]) for r in t["hair.csv"][1:]})),
                 hair_colour=_pick(rng, dict(enumerate(self.s["hair_colour"][eth]))),
                 facial_hair=_pick(rng, dict(enumerate(self.s["facial_hair"][eth]))))

        for name in LOOKS + APPROACH:
            p[name] = _pick(rng, self.save["look"][name])
        p["swing"] = _pick(rng, self.save["look"]["swing"])
        for name in ("stance",) + (("delivery",) if pit else ()):
            p[name] = _pick(rng, self.animations[name])
        for name in FROM_SAVE:
            p[name] = self._from_save(name, group, star)
        p["baserunning"] = self._rating("baserun.csv", starlevel=star, position=group)
        p["fielding"] = self._rating("fielding.csv", starlevel=star, position=group)
        p["power"] = self._rating("power.csv", starlevel=star, position=pos if pit else group)
        p["contact"] = self._rating("contact.csv", starlevel=star, position=group)
        p["durability"] = self._rating("durable.csv", skip=0)
        p["discipline"] = (self._rating("platepit.csv", skip=0) if pit
                           else self._rating("discipli.csv", skip=1, starlevel=star))
        bunt = 1 if p["power"] >= 60 else 2 if p["power"] >= 40 else 3
        p["bunting"] = self._rating("buntgen.csv", skip=1, power=bunt)

        for n in ("contact", "power"):
            half = 0 if bats == "S" else self.s["platoon_gap"][n] / 2
            for vs in "RL":
                p[f"{n}_vs_{vs}"] = max(0, min(100, round(p[n] + (-half if vs == bats else half))))

        level = "Low" if p["contact"] < 40 else "Medium" if p["contact"] < 65 else "High"
        for vs in ("R", "L"):
            side = bats if bats != "S" else ("L" if vs == "R" else "R")
            same = side == vs
            name = ("Right" if same else "Left/Switch") if vs == "R" else ("Left" if same else "Right/Switch")
            zh, zr = self._row("hczone.csv", **{"vs": vs + "HP", "bats": name, "contact vs. rhp": level})
            p[f"zones_vs_{vs}"] = " ".join(zr[3:12])
            p[f"hr_fb_ld_gb_vs_{vs}"] = "/".join(zr[15:19])
            power = min(90, max(30, round(p["power"] / 10) * 10))
            _, hr = self._row("hittend.csv", battinghand=int(side == "L"), pitchinghand=int(vs == "L"),
                              powerrating=power)
            p[f"pull_spray_oppo_vs_{vs}"] = "/".join(x.rstrip("%") for x in hr[3:6])

        if pit:
            for name, table in (("stamina", "stamina.csv"), ("control", "control.csv")):  # (control: the fastball's)
                p[name] = self._rating(table, starlevel=star, position=pos)
            p["pickoff"] = self._rating("pickoff.csv", skip=1, handedness=throws + "HP")
            vh, vr = self._row("4sfbvel.csv", starlevel=star)
            mph = int(_pick(rng, {x: _num(v) for x, v in zip(vh[1:], vr[1:]) if x}))
            p["fastball_mph"] = mph
            n = min(4, _pick(rng, self.save["count"][pos]))
            left, pitches = dict(self.save["kinds"][pos]), []
            for _ in range(n):
                k = _pick(rng, left)
                del left[k]
                if k == 3:
                    kh = t["knuckle.csv"]
                    speed = int(_pick(rng, {r[0]: _num(r[1]) for r in kh[1:]}))
                else:
                    speed = mph - self.s["pitch_mph_drop"][str(k)] + rng.randint(-2, 2)
                pitches.append(f"{E.PITCHES[k]} {speed}")
            p["pitches"] = "; ".join(pitches)
            shapes, numbers = self.save["shapes"], {n: k for k, n in E.PITCHES.items()}
            found = []
            for x in pitches:
                kind = numbers[x.rsplit(" ", 1)[0]]
                found.append(_pick(rng, shapes.get((kind, throws)) or shapes.get((kind, None)) or {4: 1}))
            p["trajectories"] = " ".join(map(str, found))
            roll = lambda table: self._rating(table, starlevel=star, position=pos)
            p["pitch_controls"] = " ".join(str(roll("control.csv")) for _ in pitches)
            moves = [roll("movement.csv") for _ in pitches]
            p["pitch_movements"] = " ".join(map(str, moves))
            p["movement"] = round(sum(moves) / len(moves)) if moves else roll("movement.csv")
        return p


COLUMNS = ("first last position second stars age ethnicity country bats throws height weight body skin face hair hair_colour "
           "facial_hair stance swing delivery contact power contact_vs_R contact_vs_L power_vs_R power_vs_L speed fielding range arm accuracy durability stealing "
           "baserunning discipline bunting stamina control movement pickoff fastball_mph pitches pitch_controls pitch_movements trajectories zones_vs_R "
           "zones_vs_L pull_spray_oppo_vs_R pull_spray_oppo_vs_L hr_fb_ld_gb_vs_R hr_fb_ld_gb_vs_L").split()


def write_csv(path, players):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(players)


def read_last_names(path):
    with open(path, encoding="utf-8") as f:
        return {k: set(v) for k, v in json.load(f).items() if k in ETHNICITIES}


def read_first_names(path):
    """the CSV of first_name and a 1 under each ethnicity it goes with"""
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return {e: {r["first_name"] for r in rows if r.get(e) == "1"} for e in ETHNICITIES}


def open_generator(rookie_big, save, settings=None, seed=None):
    """a Generator with the name lists that come with it; save: as read_save takes it"""
    own = os.path.abspath(rookie_big)
    for _ in range(4):  # (assets/data/database/rookie.big: the game's folder)
        own = os.path.dirname(own)
    own = os.path.join(own, "rookie_settings.json")
    if os.path.isfile(own):
        with open(own, encoding="utf-8-sig") as f:
            settings = {**json.load(f), **(settings or {})}
    with open(os.path.join(HERE, "rookie_asian_names.json"), encoding="utf-8") as f:
        countries = json.load(f)
    return Generator(read_tables(rookie_big), read_save(save), read_last_names(os.path.join(HERE, "rookie_last_names.json")),
                     settings, seed, read_first_names(os.path.join(HERE, "rookie_first_names.csv")), countries)


# ---- into a save --------------------------------------------------------------------------------------------------
ZONE_BIT = 14  # (the nine hot/cold zones, 2 bits each, in the vs-LHP and vs-RHP rows, in hczone.csv's order)


def ethnicity_shares(tables):
    """{ethnicity: percent} of rookies, as ethnic.csv has them"""
    total = collections.Counter()
    for r in tables["ethnic.csv"][1:]:
        total["caucasian" if r[3] == "cuacasian" else r[3]] += _num(r[2])
    return {e: 100 * total[e] / sum(total.values()) for e in ETHNICITIES}


def write_ratings(ed, k, p):
    """p's ratings, details, zones and pitches into record k"""
    pit = p["position"] in PITCHERS
    ratings = {n: p[n] for n in ("speed", "fielding", "range", "arm", "accuracy", "durability", "stealing",
                                 "baserunning")}
    ratings.update(contact_l=p["contact_vs_L"], contact_r=p["contact_vs_R"], power_l=p["power_vs_L"],
                   power_r=p["power_vs_R"])
    ed.set_ratings(k, **ratings)
    det = {n: p[n] for n in ("face", "skin", "hair", "hair_colour", "facial_hair", "body", "stance", "swing",
                             "discipline", "bunting") + LOOKS + APPROACH}
    det.update(starpower=p["stars"] - 1, prospect=0)
    for h in "RL":
        pull, spray, oppo = (int(x) for x in p[f"pull_spray_oppo_vs_{h}"].split("/"))
        side = p["bats"] if p["bats"] != "S" else ("L" if h == "R" else "R")
        det[f"lf_{h}"], det[f"rf_{h}"] = (pull, oppo) if side == "R" else (oppo, pull)
        det[f"cf_{h}"] = spray
        balls = [int(v) for v in p[f"hr_fb_ld_gb_vs_{h}"].split("/")]
        balls[3] += 100 - sum(balls)  # (some rows of hczone.csv add up to 105: the editor wants 100)
        for n, v in zip(("hr", "fly", "ld", "gb"), balls):
            det[f"{n}_{h}"] = v
    if pit:
        det.update(delivery=p["delivery"], pickoff=p["pickoff"])
    ed.set_details(k, **det)
    spans = ed._detail_spans(k)
    for h in "RL":
        at, size = spans[h]
        v = int.from_bytes(ed.x[at:at + size], "little")
        for i, z in enumerate(p[f"zones_vs_{h}"].split()):
            bit = ZONE_BIT + 2 * i
            v = (v & ~(3 << bit)) | (int(z) << bit)
        ed.x[at:at + size] = v.to_bytes(size, "little")
    if pit:
        ed.set_pitching(k, p["stamina"], max(1, p["control"]), p["fastball_mph"])
        kinds = {n: i for i, n in E.PITCHES.items()}
        thrown = [x.rsplit(" ", 1) for x in p["pitches"].split("; ") if x]
        controls = [int(x) for x in p["pitch_controls"].split()]
        moves = [int(x) for x in p["pitch_movements"].split()]
        shapes = [int(x) for x in p["trajectories"].split()]
        for slot in range(4):
            if slot < len(thrown):
                name, mph = thrown[slot]
                ed.set_pitch(k, slot, kinds[name], E.movement_kept(moves[slot]), max(1, controls[slot]), int(mph),
                             shapes[slot])
            else:
                ed.set_pitch(k, slot, 0, 0, 0, 0, 0)


def born_date(ed, p, rng=random):
    # (the date the game is at isn't needed: a birthday early in the season's year gives him the age asked for)
    return datetime.date(ed._year() - p["age"], 1, 1) + datetime.timedelta(days=rng.randrange(90))


def write_player(ed, k, p, born, number=None):
    """the generated player p into record k (one of his kind, pitcher or hitter): name, position, info, ratings,
    details, hot and cold zones and pitches. Stats, contract and clubs aren't touched"""
    code = {v: k_ for k_, v in E.PRIMARY.items()}
    second = {v: k_ for k_, v in E.SECONDARY.items()}
    pit = p["position"] in PITCHERS
    primary = code[p["position"]]
    ed.set_name(k, p["first"], p["last"])
    s = None if pit else second.get(p["second"])
    ed.set_positions(k, primary, s if s in E.second_choices(primary) else (None if pit else primary))
    ed.set_info(k, ed.info(k)["number"] if number is None else number, E.BATS.index(p["bats"]),
                E.THROWS.index(p["throws"]), p["height"], p["weight"], born)
    write_ratings(ed, k, p)


def add_free_agent(ed, p, db=None):
    """the generated player p in place of the save's worst free agent of his kind (not written: ed.write does that).
    (his key, his born date)"""
    code = {v: k for k, v in E.PRIMARY.items()}
    born = born_date(ed, p)
    k = ed.create_player(p["first"], p["last"], code[p["position"]], E.BATS.index(p["bats"]),
                         E.THROWS.index(p["throws"]), born, "Average", None, p["height"], p["weight"], db)
    write_player(ed, k, p, born)
    ed.changed.append(f"{p['first']} {p['last']}: CPU-generated ({p['position']}, {p['stars']} stars, {p['age']})")
    return k, born


def main(argv=None):
    ap = argparse.ArgumentParser(description="CPU-generated rookies, listed as a CSV")
    ap.add_argument("rookie_big")
    ap.add_argument("save_folder")
    ap.add_argument("--count", type=int, default=200)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--out", default="rookies.csv")
    ap.add_argument("--settings", help="a JSON file of frequencies (see --write-settings)")
    ap.add_argument("--write-settings", metavar="FILE", help="write the frequencies in use, to edit, and stop")
    ap.add_argument("--position", choices=sorted(GROUP))
    ap.add_argument("--stars", type=int, choices=range(1, 6))
    ap.add_argument("--age", type=int, choices=range(16, 46), metavar="16-45")
    ap.add_argument("--ethnicity", choices=ETHNICITIES)
    ap.add_argument("--body", type=int, choices=range(3))
    ap.add_argument("--first")
    ap.add_argument("--last")
    a = ap.parse_args(argv)
    try:
        settings = None
        if a.settings:
            with open(a.settings, encoding="utf-8") as f:
                settings = json.load(f)
        if a.write_settings:
            save = read_save(a.save_folder)
            out = {**DEFAULTS, **(settings or {})}
            out["handedness"] = {p: out["handedness"].get(p) or
                                 {k: v for k, v in c.items() if p not in RIGHT_THROWERS or k.endswith("/R")}
                                 for p, c in sorted(save["hand"].items())}
            for what, (key, names, _) in ANIMATIONS.items():
                out[key] = {f"{i} {names[i]}": t for i, t in animation_tiers(out, what).items()}
            with open(a.write_settings, "w", encoding="utf-8") as f:
                json.dump(out, f, indent=1)
            print("wrote", a.write_settings)
            return 0
        g = open_generator(a.rookie_big, a.save_folder, settings, a.seed)
        players = [g.player(a.position, a.stars, a.age, a.ethnicity, a.body, a.first, a.last) for _ in range(a.count)]
        write_csv(a.out, players)
    except (GeneratorError, E.EditError, OSError, ValueError, KeyError) as e:
        print("error:", e, file=sys.stderr)
        return 1
    print(f"wrote {len(players)} players to {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
