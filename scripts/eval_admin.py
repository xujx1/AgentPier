"""Run inside the AgentPier container using python - < scripts/eval_admin.py.

Passing --pilot imports the five synthetic questions. --approve records one immutable
grant. Generic grants use --dataset <snapshot> --skill <name> --versions <base> <candidate>.
The host administrator authorizes the data transfer separately from starting the run.
"""

import argparse
import os
from pathlib import Path

from agentpier import vault
from agentpier.eval_cloud import Platform
from agentpier.skills import require
from agentpier.store import Store


def pilot(p):
    versions = [
        dict(
            name="atlas-answer",
            version="1.0.0",
            remote=1,
            sha256="c2c9182d34fcc4fe34f08992c160468e23b5843c82f7c11d0a5cd6c31d557165",
        ),
        dict(
            name="atlas-answer",
            version="1.2.0",
            remote=3,
            sha256="42cd75baec4ec5f209fbc40194be6276c5d8b4ee18beffad2254cb51c82dd15d",
        ),
    ]
    require(all(v in p.db.listing("skills") for v in versions))
    questions = [
        ("France", "Paris"),
        ("Japan", "Tokyo"),
        ("Italy", "Rome"),
        ("Germany", "Berlin"),
        ("Canada", "Ottawa"),
    ]
    items = [
        dict(
            input=dict(
                url="https://example.org/" + country.lower(),
                input=f"What is the capital of {country}?",
            ),
            expectedOutput=answer,
            critical=i < 2,
        )
        for i, (country, answer) in enumerate(questions)
    ]
    name = "agentpier-capitals-en-v1"
    rows, meta = p.cloud.publish(name, items)
    ds = p.save_dataset(name, rows, meta)
    return p.manifest(ds, versions, "word")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pilot", action="store_true")
    parser.add_argument("--approve", action="store_true")
    parser.add_argument("--skill")
    parser.add_argument("--dataset")
    parser.add_argument("--versions", type=int, nargs=2)
    parser.add_argument("--rule", default="word")
    args = parser.parse_args()
    home = Path(os.environ["AGENTPIER_HOME"])
    os.environ.update(vault.load(home, Path("/vault/private")))
    p = Platform(Store(home / "agentpier.db", temporal=True))
    require(p.db.same_project())
    if args.pilot:
        require(args.approve)
        m = pilot(p)
        require(m["budget"] == 10)
        for prior in p.all("grant").values():
            if prior["dataset"]["name"] == m["dataset"]["name"]:
                require(prior == m)
    else:
        require(args.skill and args.versions and args.dataset)
        installed = {
            t.get("remote"): t
            for t in p.db.listing("skills")
            if t["name"] == args.skill
        }
        m = p.manifest(args.dataset, [installed[v] for v in args.versions], args.rule)
    print(
        "versions",
        *[t["remote"] for t in m["targets"]],
        "model",
        m["model"],
        "limit",
        m["budget"],
    )
    if args.approve:
        print("grant", p.grant(m)[:8])


if __name__ == "__main__":
    try:
        main()
    except Exception as ex:
        print("No new permission granted:", type(ex).__name__)
        raise SystemExit(1) from None
