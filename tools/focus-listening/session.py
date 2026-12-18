"""Blind trial ordering and conservative, single-listener scoring."""

import random
from collections import defaultdict

ROLES = ("reference", "current", "profile", "correction")
SITES = ("front", "behind", "above", "sweep")


def trial(seed, answers):
    rng = random.Random(seed)
    position = 0

    def tournament(entries, stage):
        nonlocal position
        rng.shuffle(entries)
        while len(entries) > 1:
            choices = entries[:2]
            rng.shuffle(choices)
            if position == len(answers):
                return dict(stage=stage, task="train", keys=choices, index=position)
            pick = answers[position]["pick"]
            winner = choices[pick] if pick in (0, 1) else choices[0]
            entries = entries[2:] + [winner]
            position += 1
        return entries[0]

    ref = tournament([f"r{i}{v}" for i in (0, 1) for v in (25, 66, 100)], "Reference")
    if isinstance(ref, dict):
        return ref
    profile = tournament([f"p{i}0" for i in range(3)], "Profile")
    if isinstance(profile, dict):
        return profile
    winners = dict(
        reference=ref, current="p00", profile=profile, correction=profile[:-1] + "1"
    )
    tests = [(role, site) for role in ROLES for site in SITES]
    rng.shuffle(tests)
    if len(answers) - position < len(tests):
        role, site = tests[len(answers) - position]
        return dict(
            stage="Listening",
            task=site,
            keys=[winners[role]],
            role=role,
            index=len(answers),
        )
    return None


def summarize(seed, answers):
    rows = defaultdict(list)
    selection = []
    for i, answer in enumerate(answers):
        t = trial(seed, answers[:i])
        if t["stage"] == "Listening":
            rows[t["role"]].append(
                dict(**answer, stimulus=t["task"], mode=t["keys"][0])
            )
        else:
            selection.append(dict(**answer, choices=t["keys"], stage=t["stage"]))
    metrics = {}
    for role, records in rows.items():
        metrics[role] = dict(
            mode=records[0]["mode"],
            directionCorrect=sum(
                r.get("direction") == r["stimulus"]
                for r in records
                if r["stimulus"] != "sweep"
            ),
            tone=sum(r["tone"] for r in records) / len(records),
            outside=sum(r["outside"] for r in records) / len(records),
            smooth=next(r["smooth"] for r in records if r["stimulus"] == "sweep"),
        )

    def improves(a, b):
        return a["tone"] > b["tone"] and all(
            a[k] >= b[k] for k in ("directionCorrect", "outside", "smooth")
        )

    ref, current, base, candidate = (metrics[k] for k in ROLES)
    if improves(candidate, ref) and improves(candidate, base):
        decision = "trial corrected profile"
    elif improves(base, ref):
        decision = "trial selected profile"
    else:
        decision = "retain MICRO reference and investigate Focus residual"
    return dict(
        profileSelectionImproved=improves(base, current),
        selection=selection,
        observations=rows,
        metrics=metrics,
        decision=decision,
    )
