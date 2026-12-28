"""Computerize ALL Rosters: every player of a dynasty that has no game played replaced by a simulated league's
(leaguesim05), written into the save. Nothing changes until apply().

  python leaguewrite05.py GAME_FOLDER SAVE_FOLDER [--years 20] [--seed 1] [--out league.csv] [--options FILE.json]
                          [--write]

  preview(game, folder, options)   -> a League: the new players, not in the save yet (report, write_csv)
  apply(game, folder, league)      -> the save written (backed up first), the backup's folder

The new players take over the save's records, pitchers' by pitchers and hitters' by hitters, so every team keeps its
size and its mix, and what a game-made rookie has is what each record gets: no stats, no history, no injury. The 30
simulated organizations go to the clubs at random. Each club keeps its contracts (so its payroll), the biggest to its
best player. Lineups, rotations and bullpens are set again. Budgets, the schedule and the Legends and other special
teams are left as they are.
"""
import argparse
import collections
import csv
import json
import os
import random
import struct
import sys

import editor05 as E
import leaguesim05 as L
import rookiegen05 as G

OPTIONS = dict(years=20, seed=None, sim={}, generator={})
NONE = (0, 0xFFFFFFFF)
RELIEVER = 0.85  # (his rank, for his pay)


class LeagueError(Exception):
    pass


def _data(game, name):
    path = os.path.join(game, "assets", "data", "database", name)
    if not os.path.isfile(path):
        raise LeagueError(f"the game's {name} isn't there (assets/data/database/{name})")
    return path


def _database(game):
    import news05 as N
    try:
        return N.Database(game)
    except N.NewsError as e:
        raise LeagueError(str(e))


def check(ed):
    """why this save can't be computerized, or None"""
    if ed.rosters:
        return "roster saves can't be computerized: pick a dynasty"
    games = ed.save.get("games") or []
    if not games:
        return "this dynasty has no schedule to check: it's left as it is"
    if any(g["played"] for g in games):
        return ("this dynasty has games played: only one with none can be computerized (a new dynasty, saved before "
                "its first game)")
    if ed.save.get("listed"):
        return "this dynasty has players on the injured list: activate them in the game first"
    return None


def open_save(folder):
    ed = E.Editor(folder)
    why = check(ed)
    if why:
        raise LeagueError(why)
    return ed


def teams(ed, db):
    """{(club 0-29, level): roster block}"""
    out, keys = {}, ed.team_keys()
    for club in range(30):
        out[club, "MLB"] = club
        for i in ed.farm(club, db):
            out[club, db.levels[keys[i]]] = i
    if len(out) != 30 * len(L.LEVELS) or any(i not in L.TEAMS[lv] for (_, lv), i in out.items()):
        raise LeagueError("this save's clubs don't each have a team at every level")
    return out


def slots(ed, blk):
    """[(roster slot, key)] of a block's players"""
    keys = struct.unpack_from("<25I", ed.x, ed._blocks()[blk] + 192)
    return [(i, k) for i, k in enumerate(keys) if k not in NONE]


class Preview:
    def __init__(self, **kw):
        self.__dict__.update(kw)

    def club_name(self, org):
        return "" if org is None else self.names[self.clubs[org]]

    def write_csv(self, path):
        order = {lv: i for i, lv in enumerate((*L.LEVELS, "FA"))}
        rows = sorted(self.league.players, key=lambda p: (self.club_name(p["org"]) or "~", order[p["level"]],
                                                          p["position"], -self.league.overall(p)))
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, ["club", "level", "salary", "years"] + G.COLUMNS, extrasaction="ignore")
            w.writeheader()
            for p in rows:
                pay = p.get("contract")
                w.writerow({**p, "club": self.club_name(p["org"]), "salary": pay[0] if pay else "",
                            "years": pay[1] if pay else ""})

    def summary(self):
        ps = self.league.players
        levels = collections.Counter(p["level"] for p in ps)
        n = max(1, len(self.tallies))
        total = sum(self.tallies, collections.Counter())
        lines = [f"{len(ps)} new players after {len(self.tallies)} simulated years (seed {self.seed}).",
                 "  ".join(f"{k} {levels[k]}" for k in (*L.LEVELS, "FA")),
                 f"An average winter: {total['retired'] // n} retired, {total['expired'] // n} contracts run out.", ""]
        rank = _ranks(self.league)
        best = sorted((p for p in ps if p["level"] == "MLB"), key=lambda p: rank[id(p)], reverse=True)[:15]
        lines.append("The best players")
        for p in best:
            lines.append(f"  {p['first'] + ' ' + p['last']:24} {p['position']:3} age {p['age']:2}  "
                         f"{p['stars']} stars  {self.club_name(p['org'])}")
        lines += ["", "Compared with the dynasty's players now", L.report(self.vanilla, ps)]
        return "\n".join(lines)


def preview(game, folder, options=None, progress=None):
    """options: OPTIONS' keys. progress(done, years): after each winter"""
    o = {**OPTIONS, **(options or {})}
    ed = open_save(folder)
    db = _database(game)
    seed = o["seed"] if o["seed"] is not None else random.randrange(1, 1_000_000)
    try:
        sim = L.sim_settings(**o["sim"])
        g = G.open_generator(_data(game, "rookie.big"), ed, o["generator"], seed)
        vanilla = L.save_league(ed)
        adjust = L.settings_from_toml(os.path.join(game, "mvp05-settings.toml")
                                      if os.path.isfile(os.path.join(game, "mvp05-settings.toml")) else None)
        league = L.League(g, G.read_tables(_data(game, "progress.big")), g.t["retire.csv"], L.league_shape(vanilla),
                          adjust, sim)
        tallies = league.run(int(o["years"]), progress)
        block = teams(ed, db)
        targets = {p["key"] for p in vanilla if p["team"] is None or p["team"] < L.SPECIAL}
        pit = lambda k: ed.positions(k)[0] in E.PITCHER
        clubs = league.rng.sample(range(30), 30)  # (the club each simulated organization becomes)
        quota = []
        for club in clubs:
            q = {}
            for level in L.LEVELS:
                keys = [k for _, k in slots(ed, block[club, level])]
                if not set(keys) <= targets:
                    raise LeagueError("a team in this save has a player whose record can't be read")
                q[level] = (sum(map(pit, keys)), sum(not pit(k) for k in keys))
            quota.append(q)
        league.settle(quota)
        league.calibrate(vanilla)
    except (G.GeneratorError, E.EditError, ValueError, KeyError) as e:
        raise LeagueError(str(e))
    _contracts(ed, block, clubs, league)
    names = {c: db.club(ed.team_keys()[c]) for c in range(30)}
    return Preview(league=league, clubs=clubs, names=names, vanilla=vanilla, tallies=tallies, seed=seed,
                   targets=targets, file=ed.file, audio={r[1]: int(r[0]) for r in g.t["audioid.csv"][1:]})


def _ranks(league):
    """{id(player): his place among the new players of his kind, 0-1}"""
    out = {}
    for pit in (False, True):
        group = sorted((p for p in league.players if (p["position"] in G.PITCHERS) == pit), key=league.overall)
        for i, p in enumerate(group):  # (a reliever a little under a starter or a regular as good at his job)
            out[id(p)] = (i + 0.5) / len(group) * (RELIEVER if p["position"] == "RP" else 1)
    return out


def _contracts(ed, block, clubs, league):
    """each club's contracts, as they are, handed to its new players: the biggest to the best"""
    rank = _ranks(league)
    for p in league.players:
        p["contract"] = None
    for org, club in enumerate(clubs):
        deals = sorted((ed.save["contracts"][k] for level in L.LEVELS for _, k in slots(ed, block[club, level])
                        if k in ed.save["contracts"]), reverse=True)
        mine = sorted((p for p in league.players if p["org"] == org), key=lambda p: rank[id(p)], reverse=True)
        for p, deal in zip(mine, deals):
            p["contract"] = tuple(deal)


# ---- into the save ------------------------------------------------------------------------------------------------
def _clear_tables(ed, keys):
    """the players' season, career and mood rows zeroed, as a game-made rookie's are (their records, ratings and
    pitching are written over)"""
    x = bytes(ed.x)
    tg, rows3, rows18, base = E._tags(x), ed._rows(), E._stat_rows(x), E._stats_list(x)[1]
    for k in keys:
        row = rows3[k]
        for t, size in E.T3250:
            if t not in (8, 9, 10):
                at = tg[t] + 4 + size * row
                ed.x[at:at + size] = bytes(size)
        for off, size in E.R16:
            at = tg[16] + off + 4 + size * row
            ed.x[at:at + size] = bytes(size)
        if k in rows18:
            for t, size in E.T1800:
                at = tg[t] + 4 + size * rows18[k]
                ed.x[at:at + size] = bytes(size)


def _drop_history(ed, keys):
    x = bytes(ed.x)
    at, groups, _ = E._history_groups(x)
    keep = [g for k, g in groups if k not in keys]
    new = bytearray(x[:at]) + struct.pack("<I", len(keep)) + b"".join(keep)
    new += E.MARKER + struct.pack("<I", len(new) + 4)
    ed.x[:] = new + (b"\xbb\x55" * (len(x) // 2 + 2))[:len(x) - len(new)]
    for c in ("_tg_", "_rows_", "_prows_"):
        ed.__dict__.pop(c, None)


def _status(level, pit, role):
    return L.LEVELS.index(level) * len(E.STATUS_PIT if pit else E.STATUS_HIT) + role


def _record(ed, k, p, audio, status):
    o, r = E._record(ed.x, ed._row(k))
    pay, years = p["contract"] or (100_000, 0)
    young = p["level"] in ("AAA", "AA", "A") and p["age"] <= 23 and p["stars"] >= 4
    # (as the game's own rookies have them: no portrait, no injury, rested, content)
    E._set_fields(r, f07=2, f0B=0, f18=pay // 100_000 - 1 if years else 0, f19=years, f1A=0, f1C=0,
                  f1D=100, f1E=0, f1F=0, f31=25, f32=status, f33=0, f34=2, f35=2, f36=2)
    # (the announcer's name for him, by last name, as the game gives its rookies; 0: none)
    struct.pack_into("<H", r, 36, 20000 + audio[p["last"]] if p["last"] in audio else 0)
    ed.x[o:o + 60] = bytes(r[36:] + r[:36])
    ed.set_details(k, prospect=int(young))


def _lineups(ed, blk, team):
    """team: {roster slot: (key, player)}: the block's staff and four lineups set for them"""
    o, roles = ed._lineup_at(blk)
    ov = L.League.overall
    arms = sorted((s for s, (_, p) in team.items() if p["position"] in G.PITCHERS),
                  key=lambda s: ov(team[s][1]), reverse=True)
    new = {}

    def take(role, order):
        new[role] = []
        for s in sorted(arms, key=order)[:roles[role][2]]:
            new[role].append(s)
            arms.remove(s)
    take("SP", lambda s: team[s][1]["position"] != "SP")  # (starters first; sorted keeps the best first)
    for role in ("CP", "SU", "MR", "LR"):
        take(role, lambda s: team[s][1]["position"] != "RP")
    ed._write_roles(blk, new)
    o, roles = ed._lineup_at(blk)
    at, cap, _ = roles["SP"]
    struct.pack_into("<I", ed.x, at + cap + 4, 0)  # (the first starter starts)
    bats = [s for s, (_, p) in team.items() if p["position"] not in G.PITCHERS]
    for which in range(4):
        vs, dh = "R" if which < 2 else "L", which in (0, 2)
        value = lambda s: (2 * team[s][1][f"contact_vs_{vs}"] + 2 * team[s][1][f"power_vs_{vs}"]
                           + team[s][1]["speed"] + team[s][1]["fielding"])
        left, pick = list(bats), {}
        for pos in ("C", "SS", "CF", "2B", "3B", "RF", "LF", "1B"):
            code = E.LINE_POS.index(pos)
            s = max(left, key=lambda s: (ed._fit(team[s][0], code), value(s)))
            pick[pos] = s
            left.remove(s)
        if dh:
            pick["DH"] = max(left, key=value)
        nine = sorted(pick, key=lambda pos: value(pick[pos]), reverse=True)
        lead = max(nine[:6], key=lambda pos: team[pick[pos]][1]["speed"])
        nine.remove(lead)
        nine.insert(0, lead)
        order = [(team[pick[pos]][0], pos) for pos in nine] + ([] if dh else [(None, "P")])
        ed.set_lineup(blk, which, order)
        ed.x[o + 48 * which] = new["SP"][0]


def _staff_end(ed, blk):
    """where a block's role lists end"""
    at, cap, count = ed._lineup_at(blk)[1]["CP"]
    return at + cap + 8 + count


def _write(ed, block, pv):
    """the league into an open save, in memory"""
    rng = random.Random(pv.seed)
    pit = lambda k: ed.positions(k)[0] in E.PITCHER
    is_pit = lambda p: p["position"] in G.PITCHERS
    by_team = collections.defaultdict(list)
    for p in pv.league.players:
        by_team[p["org"], p["level"]].append(p)
    pairs, placed, on_team = [], set(), {}
    for org, club in enumerate(pv.clubs):
        for level in L.LEVELS:
            blk = block[club, level]
            mine = slots(ed, blk)
            placed.update(k for _, k in mine)
            team = {}
            for kind in (False, True):
                here = [(s, k) for s, k in mine if pit(k) == kind]
                new = [p for p in by_team[org, level] if is_pit(p) == kind]
                if len(here) != len(new):
                    raise LeagueError("the new league doesn't fit this save's teams: preview it again")
                team.update({s: (k, p) for (s, k), p in zip(here, new)})
            on_team[blk] = team
            role = collections.Counter()
            for s, (k, p) in sorted(team.items(), key=lambda t: -pv.league.overall(t[1][1])):
                if is_pit(p):  # (Ace, Starter, Spot Starter, Closer, Relief)
                    r = p["position"]
                    code = (0 if role[r] == 0 else 1 if role[r] < 5 else 2) if r == "SP" else (3 if role[r] == 0 else 4)
                else:  # (Indispensable, Everyday, Situational, Backup)
                    r = "bat"
                    code = 0 if role[r] < 2 else 1 if role[r] < 9 else 2 if role[r] < 11 else 3
                role[r] += 1
                pairs.append((k, p, _status(level, is_pit(p), code)))
    for kind in (False, True):
        here = sorted(k for k in pv.targets - placed if pit(k) == kind)
        new = [p for p in by_team[None, "FA"] if is_pit(p) == kind]
        if len(here) != len(new):
            raise LeagueError("the new league doesn't fit this save's free agents: preview it again")
        pairs += [(k, p, _status("A", kind, 4 if kind else 3)) for k, p in zip(here, new)]

    keys = {k for k, _, _ in pairs}
    _drop_history(ed, keys)
    _clear_tables(ed, keys)
    for k, p, status in pairs:
        born = G.born_date(ed, p, rng)
        G.write_player(ed, k, p, born)
        _record(ed, k, p, pv.audio, status)
        if is_pit(p):  # (rested: his current stamina his rating)
            at = ed._prows()[k]
            v = int.from_bytes(ed.x[at:at + 24], "little")
            v = (v & ~(127 << E.CURRENT)) | (p["stamina"] << E.CURRENT)
            ed.x[at:at + 24] = v.to_bytes(24, "little")
    # (finding the teams' blocks is slow and they're asked for hundreds of times: kept while nothing moves)
    found = [ed._blocks()]
    ed._blocks = lambda: found[0]
    for blk, team in on_team.items():
        size = _staff_end(ed, blk)
        _lineups(ed, blk, team)
        if _staff_end(ed, blk) != size:  # (a shorter staff: what follows moved)
            del ed._blocks
            found = [ed._blocks()]
            ed._blocks = lambda: found[0]
    for blk in range(30):  # (no one on a trading block)
        ed.x[ed._blocks()[blk + 1] - 44:ed._blocks()[blk + 1] - 32] = bytes(12)
    del ed._blocks
    wire = ed._wire_at()  # (the trade and roster move log: of players who are gone)
    struct.pack_into("<II", ed.x, wire, 0, 0)
    ed.__dict__.pop("edits", None)
    ed.changed[:] = [f"All rosters computerized: {len(pairs)} new players"]
    return pairs


def apply(game, folder, pv):
    """the previewed league written into the save, backed up first -> the backup's folder"""
    ed = open_save(folder)
    if ed.file != pv.file:
        raise LeagueError("the save changed since the preview: preview it again")
    try:
        _write(ed, teams(ed, _database(game)), pv)
        return ed.write(game, "Before computerizing all rosters")
    except (E.EditError, KeyError, ValueError) as e:
        raise LeagueError(str(e))


def main(argv=None):
    ap = argparse.ArgumentParser(description="every player of a new dynasty replaced by a simulated league's")
    ap.add_argument("game_folder")
    ap.add_argument("save_folder")
    ap.add_argument("--years", type=int, default=20)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--options", help="a JSON file: years, seed, sim, generator")
    ap.add_argument("--out", default="league.csv")
    ap.add_argument("--write", action="store_true", help="write it into the save (without this, only the preview)")
    a = ap.parse_args(argv)
    try:
        options = dict(years=a.years, seed=a.seed)
        if a.options:
            with open(a.options, encoding="utf-8") as f:
                options.update(json.load(f))
        pv = preview(a.game_folder, a.save_folder, options)
        pv.write_csv(a.out)
        print(pv.summary())
        if a.write:
            print("written; the old save is in", apply(a.game_folder, a.save_folder, pv))
    except (LeagueError, E.EditError, OSError, ValueError) as e:
        print("error:", e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
