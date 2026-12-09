from peephole.core.incidents import IncidentTracker


def test_new_merge_close():
    t = IncidentTracker(cooldown_s=60, max_per_hour=6)
    assert t.feed(0) == "new"
    assert t.feed(30) == "merge"
    assert t.feed(80) == "merge"  # window extends from the last trigger
    assert t.merged == 2
    assert not t.close_due(140)
    assert t.close_due(141)
    assert not t.close_due(142)  # only once
    assert t.merged == 2  # still readable for the summary
    assert t.feed(200) == "new"
    assert t.merged == 0


def test_hourly_cap_suppresses_until_window_slides():
    t = IncidentTracker(cooldown_s=10, max_per_hour=2)
    assert t.feed(0) == "new"
    t.close_due(20)
    assert t.feed(20) == "new"
    t.close_due(40)
    assert t.feed(40) == "suppressed"
    assert t.feed(41) == "suppressed"  # suppressed triggers don't open an incident
    assert t.suppressed == 2
    assert t.feed(3600) == "new"  # the first start left the hour


def test_reset_clears_everything():
    t = IncidentTracker(cooldown_s=10, max_per_hour=1)
    t.feed(0)
    t.feed(1)
    t.reset()
    assert (t.merged, t.suppressed) == (0, 0)
    assert not t.close_due(100)
    assert t.feed(2) == "new"
