"""A new league made by CPU-generated rookies living through N seasons, each winter as the game runs it (read from
default.xbe). Nothing is written to a save: the league is listed as a CSV, with a report comparing it with the save's
players.

  python leaguesim05.py ROOKIE_BIG PROGRESS_BIG SAVE_FOLDER [--years 20] [--seed 1] [--out league.csv]
                        [--settings mvp05-settings.toml] [--sim sim.json] [--write-sim FILE] [--calibration 100]

The first players are rookies at the ages of the save's players. The league is the save's size, in 30 organizations of four levels (majors, AAA, AA, A) and free agents. A winter:
  1. retirements: retire.csv's chance for the age and stars, less the better he is among players of that age and
     position. A minor leaguer counts as older (AAA 6 years, AA 10, A 14; a free agent 5), with the game's caps
  2. a rookie for each retiree, with his stars: a pitcher of the same kind, a hitter of a new position
  3. some contracts run out, and the clubs take turns signing free agents, the worst club first
  4. each organization fills its levels from the majors down
  5. everyone is a year older and his ratings change (progbadj / progbinc / progbdec, pitchers progp...)

The game's: the rolls and step sizes, the retirement formula, the offsets and caps, the rookies' stars, roles and
ages, the signing turns. Estimated here: how well a player did and how much he played (from his ratings and roster
spot), how many contracts run out, the quotas each level is filled by, a player's overall, and how far the ratings
other than contact and power move (scaled to what one 2006 spring showed). Not simulated: injuries, contracts'
money, trades. The defaults (SIM) can all be changed with --sim.

The league can come out stronger or weaker than the save's, so at the end each rating is rescaled: the players keep
their order, and the values are spread as the save's hitters' and pitchers' are. --calibration 0 leaves them as the
winters did, 100 (the default) spreads them fully, and between is a mix.
"""
import argparse
import collections
import csv
import json
import sys

import editor05 as E
import rookiegen05 as G

HITTER_SKILLS = ("contact", "power", "speed", "fielding", "range", "arm", "accuracy", "discipline", "bunting",
                 "baserunning")
PITCHER_SKILLS = ("stamina", "control", "movement", "pickoff", "speed", "fielding", "discipline", "bunting")
LEVELS = ("MLB", "AAA", "AA", "A")
ORGS = 30
# the save's teams at each level (30 and 31 are the All-Star teams; 122 on, the Legends and other special teams,
# which are no club's and are left as they are)
TEAMS = {"MLB": range(0, 30), "AAA": range(32, 62), "AA": range(62, 92), "A": range(92, 122)}
SPECIAL = 122

SIM = {
    # years added to a player's age when the game asks if he retires
    "level_offsets": {"MLB": 0, "AAA": 6, "AA": 10, "A": 14, "FA": 5},
    "retirement_cap": 300,  # (a winter)
    "pitcher_cap": 60,  # (past this many, a pitcher retires only by age: 20% a year past 40)
    # percent of the free agents, the weakest, who retire too, past the cap (a winter in a real save: 372 retired)
    "free_agent_cleanup": 12,
    "rookie_age": {"18": 1, "19": 1, "20": 1},
    # --- estimates ---
    "contract_expiry": 15,  # (percent of rostered players who become free agents each winter)
    # a season's performance, 0-100: his place among his level's players, this much of it luck (percent)
    "performance_luck": 50,
    "performance": 100,  # (percent of the game's effect of performance on development; 0: none)
    "playing_time": 100,  # (percent of the game's effect of little playing time)
    # how far each rating moves, against contact and power (1.0)
    "rating_scale": {"speed": 0.4},
    "calibration": 100,
    # the players' stars: "game" (as the game makes rookies), "2005" (as the save's players), or five weights, 1-5
    "star_mix": "game",
}


def settings_from_toml(path):
    """the Dynasty Adjustments that matter here, as the game's (100, 100, 100, 0) when not given"""
    out = dict(dev_speed=100, aging=100, retirement=100, rookie_quality=0)
    if path:
        with open(path, encoding="utf-8") as f:
            for line in f:
                key, eq, value = line.split("#")[0].partition("=")
                if eq and key.strip() in out:
                    out[key.strip()] = int(value.strip().strip('"'))
    return out


def sim_settings(path=None, **over):
    """SIM, with a JSON file's keys and the given ones over it"""
    out = json.loads(json.dumps(SIM))
    given = {}
    if path:
        with open(path, encoding="utf-8") as f:
            given = json.load(f)
    given.update({k: v for k, v in over.items() if v is not None})
    for k, v in given.items():
        if k not in out:
            raise ValueError(f"no setting {k}")
        out[k] = {**out[k], **v} if isinstance(v, dict) else v
    return out


def _cumulative(roll, chances):
    """the index of the first chance the running total passes roll, or None"""
    total = 0.0
    for i, c in enumerate(chances):
        total += c
        if total > roll:
            return i
    return None


class League:
    def __init__(self, generator, progress, retire, shape, adjust, sim=None):
        """progress: progress.big's tables; retire: rookie.big's retire.csv; shape: league_shape()'s"""
        self.g, self.rng = generator, generator.rng
        self.shape, self.sim = shape, sim or sim_settings()
        self.up_x, self.down_x = adjust["dev_speed"] / 100, adjust["aging"] / 100
        self.retire_x = adjust["retirement"] / 100
        self.odds, self.steps = {}, {}
        for kind in "bp":
            for r in progress[f"prog{kind}adj.csv"][1:]:
                self.odds[kind, int(r[0]), int(r[1])] = (float(r[2]), float(r[3]), float(r[4]))
            for way, name in ((1, "inc"), (-1, "dec")):
                for r in progress[f"prog{kind}{name}.csv"][2:]:
                    self.steps[kind, way, int(r[0])] = [[float(x) for x in r[1 + 3 * i:4 + 3 * i]] for i in range(4)]
        self.retire = {int(r[0]): [float(x) for x in r[1:6]] for r in retire[1:]}
        # (the game's own star odds, or Dynasty Adjustments' Rookies, as dynasty_data.cpp has them)
        better = {1: (40, 26, 16, 11, 7), 2: (30, 25, 20, 15, 10), 3: (62, 20, 10, 6, 2)}
        if adjust["rookie_quality"] in better:
            for r in generator.t["star.csv"][1:]:
                r[2:7] = [str(x / 100) for x in better[adjust["rookie_quality"]]]
        self.hitting = {r[0]: float(r[1]) for r in generator.t["star.csv"][1:] if r[0] not in G.PITCHERS}
        self.players = []

    def rookie(self, position, stars=None, age=None):
        p = self.g.player(position=position, stars=stars, age=age)
        p.update(org=None, level="FA")
        return p

    @staticmethod
    def overall(p):
        if p["position"] in G.PITCHERS:
            return (2 * p["control"] + p["movement"] + p["stamina"] + 4 * (p["fastball_mph"] - 70)) / 5
        return (2 * p["contact"] + 2 * p["power"] + p["speed"] + p["fielding"] + p["arm"]) / 7

    # ---- retirement -----------------------------------------------------------------------------------------------
    def retirements(self):
        """the players who retire this winter, asked in the game's order"""
        span = {}  # {(age, position): (lowest overall, highest)}
        for p in self.players:
            o, key = self.overall(p), (p["age"], p["position"])
            lo, hi = span.get(key, (o, o))
            span[key] = (min(lo, o), max(hi, o))
        order = {"FA": 0, "MLB": 1, "AAA": 2, "AA": 3, "A": 4}
        gone, pitchers = [], 0
        for p in sorted(self.players, key=lambda p: order[p["level"]]):
            if len(gone) >= self.sim["retirement_cap"]:
                break
            pit = p["position"] in G.PITCHERS
            age = p["age"] + self.sim["level_offsets"][p["level"]]
            if pit and pitchers > self.sim["pitcher_cap"]:
                chance = (age - 40) * 0.2
            elif age < 24:
                continue
            elif age >= 45:
                chance = 1
            else:
                lo, hi = span.get((age, p["position"]), (0, 0))
                rank = (self.overall(p) - lo) / (hi - lo) if hi > lo else 1
                chance = self.retire[age][p["stars"] - 1] / 100 * (1 - rank) * self.retire_x
            if self.rng.random() < chance:
                gone.append(p)
                pitchers += pit
        ids = set(map(id, gone))
        free = sorted((p for p in self.players if p["level"] == "FA" and id(p) not in ids), key=self.overall)
        return gone + free[:round(len(free) * self.sim["free_agent_cleanup"] / 100)]

    def replacement(self, p):
        """the rookie who takes a retiree's place"""
        position = p["position"] if p["position"] in G.PITCHERS else G._pick(self.rng, self.hitting)
        return self.rookie(position, p["stars"], int(G._pick(self.rng, self.sim["rookie_age"])))

    # ---- clubs ----------------------------------------------------------------------------------------------------
    def club(self, org, level="MLB"):
        return [p for p in self.players if p["org"] == org and p["level"] == level]

    def strength(self, roster, position, count):
        best = sorted((self.overall(p) for p in roster if p["position"] == position), reverse=True)[:count]
        return sum(best) / count

    def signings(self):
        """the clubs take turns, the worst first, one free agent each, until none can sign another"""
        size = sum(self.shape["size"].values()) // ORGS
        orgs = collections.defaultdict(list)
        for p in self.players:
            if p["org"] is not None:
                orgs[p["org"]].append(p)
        majors = {o: [p for p in orgs[o] if p["level"] == "MLB"] for o in range(ORGS)}
        turn = sorted(range(ORGS), key=lambda o: sum(map(self.overall, majors[o])) / max(1, len(majors[o])))
        free = [p for p in self.players if p["org"] is None]
        self.rng.shuffle(free)
        pitchers = collections.Counter()
        signed = True
        while free and signed:
            signed = False
            for o in turn:
                if not free or len(orgs[o]) >= size:
                    continue
                pool = [p for p in free if pitchers[o] < 15 or p["position"] not in G.PITCHERS]
                if not pool:
                    continue
                method = self.rng.randrange(4)
                if method % 2:  # (at the club's weakest position)
                    need = min(("SP", "C", "1B", "2B", "3B", "SS", "LF", "CF", "RF"),
                               key=lambda x: self.strength(majors[o], x, {"SP": 5, "LF": 3, "CF": 3, "RF": 3}.get(x, 1)))
                    fits = G.PITCHERS if need == "SP" else (need,)
                    at = [p for p in pool if p["position"] in fits or p.get("second") in fits]
                    pool = at or pool[:1]
                best = max(pool, key=(lambda p: p["stars"]) if method < 2 else self.overall)
                free.remove(best)
                best["org"] = o
                orgs[o].append(best)
                majors[o].append(best)  # (he counts towards the club's strength from now on)
                pitchers[o] += best["position"] in G.PITCHERS
                signed = True

    def fill(self):
        """each organization's levels from the majors down: the positions first, then the best left"""
        orgs = collections.defaultdict(list)
        for p in self.players:
            if p["org"] is not None:
                orgs[p["org"]].append(p)
        for o in range(ORGS):
            left = sorted(orgs[o], key=self.overall, reverse=True)
            for level in LEVELS:
                size = self.shape["size"][level] // ORGS + (o < self.shape["size"][level] % ORGS)
                staff = round(size * self.shape["pitchers"][level])
                took = []

                def take(fits, count, second=False):
                    for p in list(left):
                        if count <= 0 or len(took) >= size:
                            break
                        if p["position"] in fits or (second and p.get("second") in fits):
                            took.append(p)
                            left.remove(p)
                            count -= 1
                    return count

                take(("SP",), 5)
                take(("RP",), staff - len(took))
                take(G.PITCHERS, staff - len(took))
                for pos in self.hitting:
                    if take((pos,), 1):
                        take((pos,), 1, second=True)
                take([*self.hitting], size - len(took))
                take(G.PITCHERS, size - len(took))
                for p in took:
                    p["level"] = level
            for p in left:
                p.update(org=None, level="FA")

    # ---- the season -----------------------------------------------------------------------------------------------
    def season_stats(self):
        """{id(player): (his place among his level's, 0-1; games played, or None)} for the rostered"""
        out, peers = {}, collections.defaultdict(list)
        for p in self.players:
            if p["level"] != "FA":
                peers[p["level"], p["position"] in G.PITCHERS].append(p)
        for group in peers.values():
            group.sort(key=self.overall)
            for i, p in enumerate(group):
                out[id(p)] = [(i + 0.5) / len(group), None]
        for o in range(ORGS):
            for level in LEVELS:
                roster = sorted(self.club(o, level), key=self.overall, reverse=True)
                starters = collections.Counter()
                for p in roster:
                    pos = p["position"]
                    starters[pos] += 1
                    if pos in G.PITCHERS:
                        games = 30 if starters[pos] <= {"SP": 5, "RP": 6}[pos] else self.rng.randrange(20)
                    else:
                        games = 130 if starters[pos] <= 1 else self.rng.randrange(60)
                    out[id(p)][1] = games
        return out

    def develop(self, p, place=None, games=None):
        """a spring's changes to his ratings. place: his performance's (0-1), games: he played; None: no effect"""
        pit = p["position"] in G.PITCHERS
        kind, age = "p" if pit else "b", min(45, max(18, p["age"]))
        up, down, same = self.odds[kind, age, p["stars"]]
        odds = (down * self.down_x, same, up * self.up_x)
        odds = [x / max(1, sum(odds)) for x in odds]
        rest = 0  # (the step roll's shift for little playing time)
        if games is not None:
            if pit and games < 20:
                rest = -games
            elif not pit and games < 30:
                rest = -20 + games * 2 / 3
            rest *= self.sim["playing_time"] / 100
        luck = self.sim["performance_luck"] / 100
        width = 3 if pit else 5

        def change(value):
            bonus = 0
            if place is not None:
                score = 100 * ((1 - luck) * place + luck * self.rng.random())
                bonus = -20 if score < 40 else -10 if score <= 60 else 0 if score <= 70 else 10 if score <= 90 else 20
                bonus *= self.sim["performance"] / 100
            way = _cumulative(max(0, self.rng.random() + bonus / 100), odds)
            if way is None or way == 1:
                return int(self.rng.random() * 3 - 1)  # (the game's: +1 one time in three)
            way = -1 if way == 0 else 1
            chances = self.steps[kind, way, age][0 if value <= 39 else 1 if value <= 59 else 2 if value <= 79 else 3]
            band = _cumulative(self.rng.random() + way * rest / 100, chances) or 0
            step = int(self.rng.random() * width) + width * band
            return way * step + ((p["stars"] - 1) // 2 if way > 0 else 0)

        def moved(n):
            return max(0, min(99, p[n] + round(change(p[n]) * self.sim["rating_scale"].get(n, 1))))

        for n in PITCHER_SKILLS if pit else HITTER_SKILLS:
            if n != "movement":  # (each pitch has its own, below)
                p[n] = moved(n)
        if pit:
            for n in ("contact", "power"):
                p[n] = moved(n)
            old = p["fastball_mph"]
            new = max(70, min(101, old + max(-3, min(3, round(change(70) / 3)))))
            p["fastball_mph"] = new
            self._develop_pitches(p, change)
        self.platoon(p)

    def _develop_pitches(self, p, change):
        """a spring's changes to each pitch besides the fastball, each rolled on its own, as the game does: control,
        movement and speed (never within 2 mph of the fastball's)"""
        scale = self.sim["rating_scale"]
        for key, n in (("pitch_controls", "control"), ("pitch_movements", "movement")):
            values = [int(v) for v in p[key].split()]
            p[key] = " ".join(str(max(0, min(99, v + round(change(v) * scale.get(n, 1))))) for v in values)
        top = p["fastball_mph"] - 2
        thrown = [x.rsplit(" ", 1) for x in p["pitches"].split("; ") if x]
        p["pitches"] = "; ".join(
            f"{n} {max(50, min(top, int(v) + max(-3, min(3, round(change(70) / 3)))))}" for n, v in thrown)
        moves = [int(v) for v in p["pitch_movements"].split()]
        if moves:
            p["movement"] = round(sum(moves) / len(moves))

    @staticmethod
    def _pitch_speeds(p, move):
        thrown = [x.rsplit(" ", 1) for x in p.get("pitches", "").split("; ") if x]
        p["pitches"] = "; ".join(f"{n} {max(50, min(100, int(v) + move))}" for n, v in thrown)

    @staticmethod
    def _pitch_shift(p, key, move):
        p[key] = " ".join(str(max(0, min(99, int(v) + move))) for v in p.get(key, "").split())

    def platoon(self, p):
        for n in ("contact", "power"):
            half = 0 if p["bats"] == "S" else self.g.s["platoon_gap"][n] / 2
            for vs in "RL":
                p[f"{n}_vs_{vs}"] = max(0, min(99, round(p[n] + (-half if vs == p["bats"] else half))))

    def season(self):
        """one winter and spring: {"retired": n, "expired": n}"""
        tally = collections.Counter()
        gone = self.retirements()
        tally["retired"] = len(gone)
        ids = set(map(id, gone))
        rookies = [self.replacement(p) for p in gone]
        self.players = [p for p in self.players if id(p) not in ids] + rookies
        for p in self.players:
            if p["org"] is not None and self.rng.random() * 100 < self.sim["contract_expiry"]:
                p.update(org=None, level="FA")
                tally["expired"] += 1
        self.signings()
        self.fill()
        stats = self.season_stats()
        for p in self.players:
            p["age"] += 1
            self.develop(p, *stats.get(id(p), (None, None)))
        return tally

    def first_stars(self, count):
        """the first players' stars (their rookies inherit them, so this is the league's mix for good), or Nones for
        the game's own odds"""
        mix = self.sim["star_mix"]
        if mix == "game":
            return [None] * count
        if mix == "2005":
            have = self.shape["stars"]
            stars = [have[i * len(have) // count] for i in range(count)]
            self.rng.shuffle(stars)
            return stars
        if len(mix) != 5 or min(mix) < 0 or sum(mix) <= 0:
            raise ValueError("the star mix is five numbers, 1 to 5 stars, not all 0")
        return self.rng.choices(range(1, 6), mix, k=count)

    def run(self, years, progress=None):
        """progress(done, years): called after each winter"""
        # (the first players: rookies, at the ages the save's players are, so they don't all grow old together)
        slots = [pos for pos, n in self.shape["positions"].items() for _ in range(n)]
        self.players = [self.rookie(pos, star, self.rng.choice(self.shape["ages"][pos]))
                        for pos, star in zip(slots, self.first_stars(len(slots)))]
        # (the first clubs: everyone a free agent)
        self.signings()
        self.fill()
        out = []
        for i in range(years):
            out.append(self.season())
            if progress:
                progress(i + 1, years)
        return out

    def settle(self, quota):
        """each organization's levels made to hold exactly what the save's teams do. quota[org][level]: (pitchers,
        hitters). An organization keeps its own players where they fit; what it's short of comes from the free agents"""
        pit = lambda p: p["position"] in G.PITCHERS
        orgs = collections.defaultdict(list)
        for p in self.players:
            if p["org"] is not None:
                orgs[p["org"]].append(p)
        got = {(o, lv): [] for o in range(ORGS) for lv in LEVELS}

        def take(pool, o, level):
            """from pool (best first) into the team, its pitchers and hitters up to the quota"""
            here = got[o, level]
            np_, nh = quota[o][level]

            def add(test, want):
                for p in list(pool):
                    if want <= 0:
                        break
                    if test(p):
                        here.append(p)
                        pool.remove(p)
                        want -= 1

            room = lambda: np_ - sum(map(pit, here))
            add(lambda p: p["position"] == "SP", min(room(), 5 - sum(p["position"] == "SP" for p in here)))
            add(pit, room())
            for pos in self.hitting:
                if nh - sum(not pit(p) for p in here) > 0 and not any(p["position"] == pos for p in here):
                    add(lambda p: p["position"] == pos, 1)
            add(lambda p: not pit(p), nh - sum(not pit(p) for p in here))

        spare = [p for p in self.players if p["org"] is None]
        for o in range(ORGS):
            left = sorted(orgs[o], key=self.overall, reverse=True)
            for level in LEVELS:
                take(left, o, level)
            spare += left
        spare.sort(key=self.overall, reverse=True)
        for level in LEVELS:
            for o in self.rng.sample(range(ORGS), ORGS):
                take(spare, o, level)
                np_, nh = quota[o][level]
                if (sum(map(pit, got[o, level])), sum(not pit(p) for p in got[o, level])) != (np_, nh):
                    raise ValueError("there aren't enough pitchers or hitters to fill every team")
        for (o, level), team in got.items():
            for p in team:
                p.update(org=o, level=level)
        for p in spare:
            p.update(org=None, level="FA")

    def calibrate(self, vanilla):
        """each rating spread as the save's is (hitters and pitchers apart), the players' order kept;
        sim["calibration"] percent of the way there"""
        weight = self.sim["calibration"] / 100
        if not weight:
            return
        for pit in (False, True):
            names = (PITCHER_SKILLS + ("fastball_mph", "contact", "power")) if pit else HITTER_SKILLS
            old = [p for p in vanilla if (p["position"] in G.PITCHERS) == pit]
            new = [p for p in self.players if (p["position"] in G.PITCHERS) == pit]
            for n in names:
                was = sorted(p[n] for p in old)
                order = sorted(new, key=lambda p: (p[n], self.rng.random()))
                for i, p in enumerate(order):
                    before = p[n]
                    p[n] = round(before + weight * (was[i * len(was) // len(order)] - before))
                    if n == "fastball_mph":
                        self._pitch_speeds(p, p[n] - before)
                    elif pit and n in ("control", "movement"):  # (each pitch's with it)
                        self._pitch_shift(p, f"pitch_{n}s", p[n] - before)
        for p in self.players:
            self.platoon(p)


def league_shape(vanilla):
    """the save's league: players at each position, each level's size and share of pitchers"""
    size, pit = {}, {}
    vanilla = [p for p in vanilla if p["team"] is None or p["team"] < SPECIAL]
    for level in LEVELS:
        here = [p for p in vanilla if p["team"] in TEAMS[level]]
        if not here:
            raise G.GeneratorError(f"the save has nobody in {level}: a dynasty save is needed")
        size[level] = len(here)
        pit[level] = sum(p["position"] in G.PITCHERS for p in here) / len(here)
    ages = collections.defaultdict(list)
    for p in vanilla:
        ages[p["position"]].append(p["age"])
    return dict(positions=dict(collections.Counter(p["position"] for p in vanilla)), size=size, pitchers=pit,
                ages=dict(ages), stars=sorted(p["stars"] for p in vanilla))


def _movement(pit):
    """a pitcher's pitches' movement, as shown, on average"""
    have = [E.movement_shown(x["movement"]) for x in pit["pitches"] if x]
    return sum(have) / len(have) if have else 0


def save_league(ed):
    """the save's players, in the terms a generated one has, for the league's size and the report"""
    out = []
    for k in ed.save["names"]:
        if not ed.name(k).strip() or ed.name(k).startswith("Default"):
            continue
        try:
            pos = E.PRIMARY[ed.positions(k)[0]]
            r, i, d = ed.ratings(k), ed.info(k), ed.details(k)
            pit = ed.pitches(k) if pos in G.PITCHERS else None
        except (E.EditError, KeyError, IndexError):
            continue
        p = dict(key=k, position=pos, age=ed._year() - i["born"].year if i["born"] else 25, team=ed.save["placed"].get(k),
                 name=ed.name(k), born=i["born"], bats=E.BATS[i["bats"]],
                 stars=d.get("starpower", 0) + 1, contact=(r["contact_l"] + r["contact_r"]) / 2,
                 power=(r["power_l"] + r["power_r"]) / 2,
                 **{n: r[n] for n in ("speed", "fielding", "range", "arm", "accuracy", "baserunning")},
                 discipline=d.get("discipline", 50), bunting=d.get("bunting", 50))
        if pos in G.PITCHERS:
            if not pit:
                continue
            p.update(stamina=pit["stamina"], control=pit["fastball"]["control"],
                     fastball_mph=pit["fastball"]["velocity"], pickoff=d.get("pickoff", 50),
                     movement=_movement(pit))
        out.append(p)
    return out


def report(vanilla, league):
    lines = []

    def both(title, pick, value):
        a, b = [value(p) for p in vanilla if pick(p)], [value(p) for p in league if pick(p)]
        mean = lambda v: f"{sum(v) / len(v):5.1f}" if v else "    -"
        lines.append(f"  {title:34} {mean(a)}  {mean(b)}")

    def share(title, test):
        a = 100 * sum(map(test, vanilla)) / len(vanilla)
        b = 100 * sum(map(test, league)) / len(league)
        lines.append(f"  {title:34} {a:5.1f}  {b:5.1f}")

    lines.append(f"{'':36} 2005   new")
    lines.append("ages (percent of players)")
    for lo, hi in ((16, 21), (22, 25), (26, 29), (30, 33), (34, 37), (38, 60)):
        share(f"{lo}-{hi}", lambda p: lo <= p["age"] <= hi)
    lines.append("stars (percent of players)")
    for s in range(1, 6):
        share(f"{s}", lambda p: p["stars"] == s)
    for title, pit, names in (("hitters", False, ("contact", "power", "speed", "fielding", "arm")),
                              ("pitchers", True, ("control", "stamina", "fastball_mph"))):
        is_kind = lambda p: (p["position"] in G.PITCHERS) == pit
        lines.append(f"{title} (averages)")
        for n in names:
            both(n, is_kind, lambda p: p[n])
        for lo, hi in ((16, 23), (24, 29), (30, 45)):
            both(f"{names[0]}, age {lo}-{hi}", lambda p: is_kind(p) and lo <= p["age"] <= hi, lambda p: p[names[0]])
        lines.append(f"{title}: the best 10% (averages)")
        for n in names:
            top = [sorted((p[n] for p in side if is_kind(p)), reverse=True) for side in (vanilla, league)]
            lines.append(f"  {n:34} " + "  ".join(f"{sum(t[:len(t) // 10]) / (len(t) // 10):5.1f}" for t in top))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="a new league after N simulated seasons")
    ap.add_argument("rookie_big")
    ap.add_argument("progress_big")
    ap.add_argument("save_folder")
    ap.add_argument("--years", type=int, default=20)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--out", default="league.csv")
    ap.add_argument("--settings", help="mvp05-settings.toml, for Dynasty Adjustments")
    ap.add_argument("--sim", help="a JSON file of the simulation's settings (see --write-sim)")
    ap.add_argument("--write-sim", metavar="FILE", help="write the simulation's settings, to edit, and stop")
    ap.add_argument("--calibration", type=int, help="percent the ratings are spread as the save's (default 100)")
    if argv is None:
        argv = sys.argv[1:]
    if "--write-sim" in argv:
        with open(argv[argv.index("--write-sim") + 1], "w", encoding="utf-8") as f:
            json.dump(SIM, f, indent=2)
        return 0
    a = ap.parse_args(argv)
    try:
        sim = sim_settings(a.sim, calibration=a.calibration)
        ed = E.Editor(a.save_folder)
        g = G.open_generator(a.rookie_big, ed, seed=a.seed)
        vanilla = save_league(ed)
        league = League(g, G.read_tables(a.progress_big), g.t["retire.csv"], league_shape(vanilla),
                        settings_from_toml(a.settings), sim)
        years = league.run(a.years)
        league.calibrate(vanilla)
        with open(a.out, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, G.COLUMNS + ["org", "level"], extrasaction="ignore")
            w.writeheader()
            w.writerows(league.players)
    except (G.GeneratorError, E.EditError, OSError, ValueError, KeyError) as e:
        print("error:", e, file=sys.stderr)
        return 1
    total = sum(years, collections.Counter())
    n = max(1, len(years))
    levels = collections.Counter(p["level"] for p in league.players)
    print(f"{len(league.players)} players; a winter's average: {total['retired'] // n} retired and replaced, "
          f"{total['expired'] // n} contracts run out")
    print("levels:", ", ".join(f"{k} {levels[k]}" for k in (*LEVELS, "FA")))
    print(report(vanilla, league.players))
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
