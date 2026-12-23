"""Two requests reading a company's settings for the first time at once must both get the same row.

Before, both saw "no row yet", both inserted, and the second hit the one-row-per-company constraint (500).
"""

import threading
import time

from app.smart import get_smart
from tests.calls_helpers import scoped
from tests.helpers import make_org


def test_parallel_first_use_returns_one_row():
    org_id = make_org("Race Co", "race@example.com")[0]
    out: dict = {}

    a = scoped(org_id)
    first = get_smart(a)  # inserted, not committed yet

    def other():
        with scoped(org_id) as b:
            row = get_smart(b)  # waits on the unique index until `a` commits, then reuses its row
            out["id"] = row.id
            b.commit()

    t = threading.Thread(target=other)
    t.start()
    time.sleep(0.5)
    a.commit()
    first_id = first.id
    a.close()
    t.join(timeout=20)
    assert out.get("id") == first_id
