import pytest

from src.outreach import tracker as t

ROW = {"chain": "False", "has_trade_name": "True", "licence": "1", "name": "Cafe A", "vertical": "Coffee / cafe",
       "tier": "core", "local_area": "Kitsilano", "employees": "3", "address": "1 OAK ST"}


@pytest.fixture
def db():
    conn = t.connect(":memory:")
    t.import_shops(conn, [ROW, {**ROW, "licence": "2", "name": "Cafe B"}, {**ROW, "licence": "3", "chain": "True"}],
                   "vancouver")
    conn.execute("UPDATE shops SET email='info@cafe' || licence || '.ca', email_url='https://x.ca/contact',"
                 " email_seen_at='2026-12-17', no_solicit_notice=0")
    return conn


def code(db, licence="1"):
    return db.execute("SELECT code FROM shops WHERE licence=?", (licence,)).fetchone()[0]


def test_import_skips_chains_and_keeps_codes(db):
    before = code(db)
    assert t.import_shops(db, [ROW], "vancouver") == 0 and code(db) == before
    assert db.execute("SELECT COUNT(*) FROM shops").fetchone()[0] == 2


def test_repeated_sync_does_not_double_count(db):
    assert t.log(db, code(db), "email_sent", external_id="m1") and not t.log(db, code(db), "email_sent", external_id="m1")
    t.log(db, code(db), "email_sent", external_id="m2")
    assert t.summary(db)[0]["email_sent"] == 1                      # shops, not emails


def test_only_proven_unsuppressed_addresses_are_sendable(db):
    assert len(t.sendable(db)) == 2
    t.log(db, code(db), "unsubscribed")
    assert [r["licence"] for r in t.sendable(db)] == ["2"]
    t.suppress(db, "CAFE2.ca", "asked")
    assert t.sendable(db) == []


@pytest.mark.parametrize("change", ["email_url=NULL", "no_solicit_notice=NULL", "no_solicit_notice=1", "loyalty='found'"])
def test_missing_proof_or_loyalty_blocks_sending(db, change):
    db.execute(f"UPDATE shops SET {change}")
    assert t.sendable(db) == []


def test_unknown_event_or_shop_is_refused(db):
    with pytest.raises(ValueError):
        t.log(db, code(db), "typo")
    with pytest.raises(ValueError):
        t.log(db, "nope", "paid")


def test_no_solicitation_notice_is_recognised():
    from src.outreach.finder import has_notice
    for text in ("No unsolicited emails please.", "We do not accept solicitations", "Please, no sales emails",
                 "Unsolicited messages will not be answered"):
        assert has_notice([text]), text
    for text in ("No reservations. Email info@cafe.ca", "Sign up for marketing emails. No spam", "No cash"):
        assert has_notice([text]) is ("No spam" in text), text      # newsletter 'no spam' errs on the safe side


def test_finder_sample_is_stable_and_resumable(db):
    from src.outreach import finder
    first = finder.pick(db, ["Coffee / cafe"], 1)
    finder.save(db, first[0]["code"], {"finder_status": "no_website"})
    assert finder.pick(db, ["Coffee / cafe"], 1) == []              # the same shop, already done
    assert len(finder.pick(db, ["Coffee / cafe"], None)) == 1
