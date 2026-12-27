"""A new league made by CPU-generated rookies living through N seasons: development, aging, retirement and a draft
each winter, with the game's own tables. Nothing is written to a save: the league is listed as a CSV, with a report
comparing it with the save's players.

  python leaguesim05.py ROOKIE_BIG PROGRESS_BIG SAVE_FOLDER [--years 20] [--seed 1] [--out league.csv]
                        [--settings mvp05-settings.toml] [--extra 11]

The league is the save's size, with as many players at each position (a generated player goes into the record of one
of his kind). Each winter everyone is a year older; ratings change; players retire (retire.csv); each position drafts
a rookie for every retiree and --extra percent of the position more, then lets its weakest go. Stars never change.
Clubs, contracts and budgets aren't simulated.

The tables alone leave the league far stronger than 2005's, so at the end each rating is rescaled (--raw: not): the
players keep their order, and the values are spread as the save's hitters' and pitchers' are.

Assumed (the game's own offseason code isn't known):
  * progbadj / progpadj.csv: each rating rolls up, down or same on its own, every year
  * progbinc / progbdec (pitchers: progp...): how far, by age and the rating now (0-39, 40-59, 60-79, 80-99)
  * a pitch's mph moves a quarter as far as a rating would
"""
import argparse
import collections
import csv
import sys

import editor05 as E
import rookiegen05 as G

HITTER_SKILLS = ("contact", "power", "speed", "fielding", "range", "arm", "accuracy", "discipline", "bunting",
                 "baserunning")
PITCHER_SKILLS = ("stamina", "control", "movement", "pickoff", "speed", "fielding", "discipline", "bunting")
STEPS = ((1, 5), (6, 10), (11, 15))
PROTECTED = 3  # (seasons a draftee is safe from being let go)
AGE_PENALTY = 2.0  # (points off a player's standing for each year past 30, when the weakest are let go)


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


class League:
    def __init__(self, generator, progress, retire, slots, adjust, extra=11):
        """progress: progress.big's tables; retire: rookie.big's retire.csv; slots: {position: players}"""
        self.g, self.rng, self.slots, self.extra = generator, generator.rng, slots, extra
        self.up_x, self.down_x = adjust["dev_speed"] / 100, adjust["aging"] / 100
        self.retire_x = adjust["retirement"] / 100
        self.odds, self.steps = {}, {}
        for kind in "bp":
            for r in progress[f"prog{kind}adj.csv"][1:]:
                self.odds[kind, int(r[0]), int(r[1])] = (float(r[2]), float(r[3]))
            for way, name in ((1, "inc"), (-1, "dec")):
                for r in progress[f"prog{kind}{name}.csv"][2:]:
                    self.steps[kind, way, int(r[0])] = [[float(x) for x in r[1 + 3 * i:4 + 3 * i]] for i in range(4)]
        self.retire = {int(r[0]): [float(x) for x in r[1:6]] for r in retire[1:]}
        # (the game's own star odds, or Dynasty Adjustments' Rookies, as dynasty_data.cpp has them)
        better = {1: (40, 26, 16, 11, 7), 2: (30, 25, 20, 15, 10), 3: (62, 20, 10, 6, 2)}
        if adjust["rookie_quality"] in better:
            for r in generator.t["star.csv"][1:]:
                r[2:7] = [str(x / 100) for x in better[adjust["rookie_quality"]]]
        generator.used.clear()  # (the save's players all go)
        self.players = []

    def rookie(self, position):
        p = self.g.player(position=position)
        p["years"] = 0
        return p

    def develop(self, p):
        pit = p["position"] in G.PITCHERS
        kind, age = "p" if pit else "b", min(45, max(18, p["age"]))
        up, down = self.odds[kind, age, p["stars"]]
        up, down = up * self.up_x, down * self.down_x
        if up + down > 1:
            up, down = up / (up + down), down / (up + down)

        def change(value):
            roll = self.rng.random()
            way = 1 if roll < up else -1 if roll < up + down else 0
            if not way:
                return 0
            chances = self.steps[kind, way, age][min(3, max(0, (value - 20) // 20))]
            return way * self.rng.randint(*self.rng.choices(STEPS, chances)[0])

        for n in PITCHER_SKILLS if pit else HITTER_SKILLS:
            p[n] = max(0, min(99, p[n] + change(p[n])))
        if pit:
            for n in ("contact", "power"):
                p[n] = max(0, min(99, p[n] + change(p[n])))
            old = p["fastball_mph"]
            new = max(70, min(101, old + round(change(70) / 4)))
            p["fastball_mph"] = new
            thrown = [x.rsplit(" ", 1) for x in p["pitches"].split("; ") if x]
            p["pitches"] = "; ".join(f"{n} {max(50, min(100, int(v) + new - old))}" for n, v in thrown)
        self.platoon(p)

    def retires(self, p):
        age = p["age"]
        if age >= 45:
            return True
        if age not in self.retire:
            return False
        return self.rng.random() * 100 < self.retire[age][p["stars"] - 1] * self.retire_x

    @staticmethod
    def overall(p):
        if p["position"] in G.PITCHERS:
            return (2 * p["control"] + p["movement"] + p["stamina"] + 4 * (p["fastball_mph"] - 70)) / 5
        return (2 * p["contact"] + 2 * p["power"] + p["speed"] + p["fielding"] + p["arm"]) / 7

    def standing(self, p):
        young = 2 * p["stars"] if p["age"] < 26 else 0
        return self.overall(p) + young - AGE_PENALTY * max(0, p["age"] - 30)

    def calibrate(self, vanilla):
        """each rating spread as the save's is (hitters and pitchers apart), the players' order kept"""
        for pit in (False, True):
            names = (PITCHER_SKILLS + ("fastball_mph", "contact", "power")) if pit else HITTER_SKILLS
            old = [p for p in vanilla if (p["position"] in G.PITCHERS) == pit]
            new = [p for p in self.players if (p["position"] in G.PITCHERS) == pit]
            for n in names:
                was = sorted(p[n] for p in old)
                order = sorted(new, key=lambda p: (p[n], self.rng.random()))
                before = {id(p): p[n] for p in new}
                for i, p in enumerate(order):
                    p[n] = round(was[i * len(was) // len(order)])
                if n == "fastball_mph":
                    for p in new:
                        thrown = [x.rsplit(" ", 1) for x in p["pitches"].split("; ") if x]
                        move = p[n] - before[id(p)]
                        p["pitches"] = "; ".join(f"{k} {max(50, min(100, int(v) + move))}" for k, v in thrown)
        for p in self.players:
            self.platoon(p)

    def platoon(self, p):
        for n in ("contact", "power"):
            half = 0 if p["bats"] == "S" else self.g.s["platoon_gap"][n] / 2
            for vs in "RL":
                p[f"{n}_vs_{vs}"] = max(0, min(99, round(p[n] + (-half if vs == p["bats"] else half))))

    def season(self):
        """one winter: {"retired": n, "drafted": n, "released": n}"""
        tally = collections.Counter()
        for p in self.players:
            p["age"] += 1
            p["years"] += 1
            self.develop(p)
        stay = [p for p in self.players if not self.retires(p)]
        tally["retired"] = len(self.players) - len(stay)
        out = []
        for pos, size in self.slots.items():
            here = [p for p in stay if p["position"] == pos]
            drafted = [self.rookie(pos) for _ in range(size - len(here) + round(size * self.extra / 100))]
            tally["drafted"] += len(drafted)
            here += drafted
            # (let go: the weakest of those past their first seasons; a star's promise counts for the young)
            here.sort(key=lambda p: (p["years"] < PROTECTED, self.standing(p)), reverse=True)
            tally["released"] += len(here) - size
            out += here[:size]
        self.players = out
        return tally

    def run(self, years):
        self.players = [self.rookie(pos) for pos, size in self.slots.items() for _ in range(size)]
        return [self.season() for _ in range(years)]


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
        p = dict(position=pos, age=ed._year() - i["born"].year if i["born"] else 25,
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
    ap.add_argument("--raw", action="store_true", help="ratings as the tables leave them, not spread as the save's")
    ap.add_argument("--extra", type=float, default=11, help="rookies beyond the retirees, percent of each position")
    a = ap.parse_args(argv)
    try:
        ed = E.Editor(a.save_folder)
        g = G.open_generator(a.rookie_big, ed, seed=a.seed)
        vanilla = save_league(ed)
        slots = dict(collections.Counter(p["position"] for p in vanilla))
        league = League(g, G.read_tables(a.progress_big), g.t["retire.csv"], slots,
                        settings_from_toml(a.settings), a.extra)
        years = league.run(a.years)
        if not a.raw:
            league.calibrate(vanilla)
        with open(a.out, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, G.COLUMNS + ["years"], extrasaction="ignore")
            w.writeheader()
            w.writerows(league.players)
    except (G.GeneratorError, E.EditError, OSError, ValueError, KeyError) as e:
        print("error:", e, file=sys.stderr)
        return 1
    total = sum(years, collections.Counter())
    print(f"{len(league.players)} players; a winter's average: {total['retired'] // len(years)} retired, "
          f"{total['drafted'] // len(years)} drafted, {total['released'] // len(years)} let go")
    print(report(vanilla, league.players))
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
