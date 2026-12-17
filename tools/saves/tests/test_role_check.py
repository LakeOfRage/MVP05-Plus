"""news05.role_check, the game's scoring of a player's role (default.xbe 0x45FBA0), against the Current Contract
screens of the 2007-07-31 Royals save (41 games): each player's status and season, and the playing-time sentence the
game showed. python tests/test_role_check.py"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import news05 as N

G = 41
# (name, status code, pitcher, season, in the rotation, the screen's playing time, the score it should be)
CASES = [
    ("Uribe", 1, False, dict(ab=155, bb=2, sf=0), False, "content", 24),
    ("Sheffield", 0, False, dict(ab=154, bb=4, sf=0), False, "happy", 24),
    ("Brassard", 2, False, dict(ab=112, bb=5, sf=0), False, "no complaints", 13),
    ("Murphy", 3, False, dict(ab=77, bb=5, sf=0), False, "somewhat unhappy", 13),
    ("DeJesus", 2, False, dict(ab=90, bb=1, sf=0), False, "not happy", 8),
    ("Buck", 0, False, dict(ab=121, bb=2, sf=0), False, "really unhappy", 0),
    ("Berroa", 0, False, dict(ab=98, bb=1, sf=0), False, "very unhappy", 0),
    ("Long", 2, False, dict(ab=47, bb=0, sf=0), False, "not at all happy", 0),
    ("Greinke", 1, True, dict(g=9, outs=186, sv=0, gs=9), True, "happy", 24),
    ("Affeldt", 3, True, dict(g=18, outs=48, sv=16, gs=0, bs=0), False, "somewhat unhappy", 13),
    ("Frasor", 4, True, dict(g=9, outs=24, sv=0, gs=0, bs=0), False, "really unhappy", 0),
]
bad = 0
for name, code, pit, s, rot, screen, want in CASES:
    got = N.role_check(code, pit, G, s, rot)["score"]
    if got != want:
        bad += 1
        print(f"x {name}: {got}, want {want} (the screen: {screen})")
assert N.role_check(0, False, 10, dict(ab=5), False)["score"] == 13  # (under 15 games: content)
# the other parts: the contract fields as the screens had them (Webb "vastly underpaid": 0, 0, 2), the tiers
assert N.contract_part(2, 2, 2) == 23 and N.contract_part(0, 0, 2) == 2
assert [N._tier(v, 10, 0.3) for v in (14, 12, 10, 8, 3)] == [24, 15, 12, 9, 0]
assert N.happiness(0, 41, (24, 25, 24, 25))["total"] >= 95 and N.happiness(0, 41, (0, 0, 0, 0))["total"] == 0
for ab, choice, want in ((110, 2, 24), (110, 100, 8), (125, 1, 24), (125, 100, 8)):  # (the Dynasty Adjustments' choices)
    assert N.role_check(1, False, G, dict(ab=ab), False, hitters=choice)["score"] == want, (ab, choice)
# closers (the experimental setting): 6 save chances in 41 games is a Closer at one every 7, Relief at the game's 0.2
assert N.role_check(3, True, G, dict(g=12, outs=36, sv=5, bs=1, gs=0), False, closers=0.14)["earned"] == 3
assert N.role_check(3, True, G, dict(g=12, outs=36, sv=5, bs=1, gs=0), False)["earned"] != 3
print("all good" if not bad else f"{bad} wrong")
sys.exit(1 if bad else 0)
