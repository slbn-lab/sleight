"""Exercise every blind trial without touching a listener's record."""
from session import ROLES, SITES, summarize, trial

for seed in range(16):
    answers = []
    for i in range(23):
        current = trial(seed, answers)
        assert current["index"] == i
        if i < 7:
            assert len(set(current["keys"])) == 2
            answers.append({"pick": (-1, 0, 1)[i % 3]})
        else:
            presentation = current["task"]
            response = {"tone": 3, "outside": 3}
            response.update({"smooth": 3} if presentation == "sweep" else {"direction": presentation})
            answers.append(response)
    assert trial(seed, answers) is None
    result = summarize(seed, answers)
    assert set(result["metrics"]) == set(ROLES)
    for group in result["observations"].values():
        assert sorted(r["stimulus"] for r in group) == sorted(SITES)
    assert result["decision"].startswith("retain MICRO")
