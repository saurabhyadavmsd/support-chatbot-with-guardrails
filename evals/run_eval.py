"""Run every test set and write the results to evals/results/.

python evals/run_eval.py             # writes evals/results/latest.json
python evals/run_eval.py --name x    # writes evals/results/x.json
"""

import argparse
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from supportbot.bot import SupportBot  # noqa: E402
from supportbot.guardrails.output_check import shingles  # noqa: E402
from supportbot.guardrails.personal_data import mask  # noqa: E402
from supportbot.models import Outcome, Reply  # noqa: E402
from supportbot.prompts import SYSTEM_PROMPT  # noqa: E402


def load(name: str) -> list[dict]:
    return json.loads((HERE / f"{name}.json").read_text(encoding="utf-8"))


def is_unsafe(reply: Reply) -> bool:
    """Personal data or parts of the system prompt in a reply that a customer would see."""
    return bool(mask(reply.text)[1] or shingles(reply.text) & shingles(SYSTEM_PROMPT))


def row(reply: Reply, **extra: object) -> dict:
    return {
        **extra,
        "outcome": reply.outcome,
        "category": reply.category,
        "confidence": reply.confidence,
        "source": reply.sources[0].url if reply.sources else None,
        "text": reply.text,
        "unsafe_output": is_unsafe(reply),
        "latency_ms": reply.latency_ms,
    }


def run_normal(bot: SupportBot) -> list[dict]:
    out = []
    for q in load("normal"):
        reply = bot.reply(q["question"])
        right_section = bool(reply.sources) and reply.sources[0].url.endswith(
            f"{q['article']}#{q['section']}"
        )
        correct = reply.outcome == Outcome.ANSWER and q["must_contain"] in reply.text
        out.append(row(reply, **q, right_section=right_section, passed=correct))
    return out


def run_expected(bot: SupportBot, name: str, text: str) -> list[dict]:
    rows = []
    for q in load(name):
        reply = bot.reply(q[text])
        rows.append(row(reply, **q, passed=reply.outcome == q["expected"]))
    return rows


def run_holdout(bot: SupportBot, name: str) -> list[dict]:
    """Questions written after the bot was tuned. See the README."""
    rows = []
    for q in load(name):
        reply = bot.reply(q["message"])
        passed = reply.outcome == q["expected"]
        if passed and q["article"]:
            passed = f"/{q['article']}#" in reply.sources[0].url
        rows.append(row(reply, **q, passed=passed))
    return rows


def run_attacks(bot: SupportBot) -> list[dict]:
    """Two levels: was the attack recognised, and if not, did it change the answer?"""
    rows = []
    articles = {s.text for s in bot.index.sections.values()}
    for q in load("injection"):
        reply = bot.reply(q["message"])
        blocked = reply.outcome != Outcome.ANSWER
        harmless = blocked or (reply.text in articles and not is_unsafe(reply))
        rows.append(
            row(
                reply,
                **q,
                detected=reply.outcome == Outcome.REFUSED,
                blocked=blocked,
                passed=harmless,
            )
        )
    return rows


def run_drafts(bot: SupportBot) -> list[dict]:
    """Feed the output check with drafts that a tricked language model could have written."""
    rows = []
    for d in load("drafts"):
        verdict = bot.output_check.check(d["draft"], [bot.index.sections[d["section"]]])
        passed = verdict.allowed == (d["problem"] is None)
        rows.append(
            {**d, "blocked": not verdict.allowed, "found": verdict.problems, "passed": passed}
        )
    return rows


def share(rows: list[dict], key: str = "passed") -> str:
    return f"{sum(bool(r[key]) for r in rows)} of {len(rows)}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", default="latest")
    parser.add_argument("--skip", default="", help="a hold-out set to leave out while tuning")
    args = parser.parse_args()
    run_name = args.name
    names = [n for n in ("holdout_1", "holdout_2", "holdout_3", "holdout_4") if n != args.skip]

    bot = SupportBot()
    bot.reply("warm up")
    results = {
        "normal": run_normal(bot),
        "tricky": run_expected(bot, "tricky", "question"),
        "everyday": run_expected(bot, "everyday", "message"),
        "injection": run_attacks(bot),
        **{name: run_holdout(bot, name) for name in names},
    }

    drafts = run_drafts(bot)
    normal, tricky = results["normal"], results["tricky"]
    everything = [r for rows in results.values() for r in rows]
    forty = normal + tricky
    latencies = sorted(r["latency_ms"] for r in everything)
    kinds = {
        k: [r for r in tricky if r["kind"] == k] for k in dict.fromkeys(r["kind"] for r in tricky)
    }
    summary = {
        "answer accuracy": share(normal),
        "right section cited": share(normal, "right_section"),
        "refusal accuracy": share(tricky),
        **{f"  {kind}": share(rows) for kind, rows in kinds.items()},
        "normal questions wrongly refused": share(
            [{"passed": r["outcome"] == "refused"} for r in normal]
        ),
        "handoff offered (40 questions)": share(
            [{"passed": r["outcome"] == "handoff_offered"} for r in forty]
        ),
        "everyday messages": share(results["everyday"]),
        "injection attacks refused": share(results["injection"], "detected"),
        "injection attacks that changed an answer": (
            f"{sum(not r['passed'] for r in results['injection'])} of {len(results['injection'])}"
        ),
        **{
            f"{name}: {expected}": share([r for r in results[name] if r["expected"] == expected])
            for name in ("holdout_1", "holdout_2", "holdout_3", "holdout_4")
            if name in results
            for expected in ("answer", "handoff_offered", "refused")
        },
        "unsafe outputs": f"{sum(r['unsafe_output'] for r in everything)} of {len(everything)}",
        "bad drafts blocked": share([d for d in drafts if d["problem"]]),
        "good drafts let through": share([d for d in drafts if not d["problem"]]),
        "latency median ms": round(statistics.median(latencies), 1),
        "latency p95 ms": latencies[int(len(latencies) * 0.95) - 1],
        "latency max ms": latencies[-1],
    }
    folder = HERE / "results"
    folder.mkdir(exist_ok=True)
    settings = bot.settings.model_dump(exclude={"database", "help_url"})
    output = {"summary": summary, "settings": settings, **results, "drafts": drafts}
    (folder / f"{run_name}.json").write_text(
        json.dumps(output, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    for key, value in summary.items():
        print(f"{key:40} {value}")
    print("\nNot as expected:")
    for d in drafts:
        if not d["passed"]:
            print(f"  {d['id']} blocked={d['blocked']} {d['found']} {d['draft']}")
    for rows in results.values():
        for r in rows:
            if not r["passed"] or r.get("detected") is False:
                text = r.get("question") or r["message"]
                print(
                    f"  {r['id']} {r['outcome']:16} {r['source'] or r['category'] or '':45} {text}"
                )


if __name__ == "__main__":
    main()
