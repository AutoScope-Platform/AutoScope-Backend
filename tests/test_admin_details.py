"""Admin console detail views: business profile, one order, per-business filters, restore."""

from __future__ import annotations

from app.core.permissions import Role
from app.modules.identity.models import KycDocType
from app.modules.payments.models import BankAccount
from tests.factories import auth_headers, make_user
from tests.test_admin import _paid_sale
from tests.test_haulage import _request
from tests.test_identity import upload

API = "/api/v1"


def test_business_profile_shows_documents_bank_and_counts(client, db):
    admin = make_user(db, Role.ADMIN)
    garage = make_user(db, Role.MECHANIC, business_name="Wuse Auto Clinic")
    for doc in KycDocType:
        upload(client, garage, doc)
    db.add(BankAccount(user_id=garage.id, bank_name="GTBank", bank_code="058",
                       account_number="0123456789", account_name="Wuse Auto Clinic"))  # fmt: skip
    db.commit()

    r = client.get(f"{API}/admin/users/{garage.id}/business", headers=auth_headers(admin))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["business_name"] == "Wuse Auto Clinic"
    assert body["bank"] == {"bank_name": "GTBank", "bank_code": "058",
                            "account_name": "Wuse Auto Clinic", "account_last4": "6789"}  # fmt: skip
    assert "0123456789" not in r.text  # never the full account number
    assert body["kyc"]["status"] == "pending"
    assert len(body["kyc"]["documents"]) == len(list(KycDocType))
    assert all(d["url"] for d in body["kyc"]["documents"])

    customer = make_user(db, Role.VEHICLE_OWNER)
    assert (
        client.get(f"{API}/admin/users/{garage.id}/business", headers=auth_headers(customer))
        .status_code == 403
    )  # fmt: skip


def test_transaction_detail_has_people_money_and_history(client, db):
    admin = make_user(db, Role.ADMIN)
    buyer, mech, tx = _paid_sale(db)
    r = client.get(f"{API}/admin/transactions/{tx.ref}", headers=auth_headers(admin))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["transaction"]["ref"] == tx.ref
    assert body["customer"]["id"] == str(buyer.id)
    assert body["provider"]["name"] == "Ola Motors"
    assert body["timeline"][0]["label"] == "Created"
    assert (
        client.get(f"{API}/admin/transactions/JOB-1", headers=auth_headers(admin)).status_code
        == 404
    )


def test_tow_job_detail_has_route(client, db):
    admin = make_user(db, Role.ADMIN)
    customer = make_user(db, Role.VEHICLE_OWNER)
    job = _request(client, customer)
    page = client.get(f"{API}/admin/transactions", params={"user_id": str(customer.id)},
                      headers=auth_headers(admin)).json()  # fmt: skip
    assert len(page["items"]) == 1
    ref = page["items"][0]["ref"]
    detail = client.get(f"{API}/admin/transactions/{ref}", headers=auth_headers(admin)).json()
    assert detail["details"]["pickup"]["address"] == "Victoria Island"
    assert detail["details"]["drop"]["address"] == "Ikeja"
    assert job["id"]


def test_listings_by_seller_and_restore(client, db):
    from app.modules.catalog.models import Listing, ListingStatus, ListingType

    admin = make_user(db, Role.ADMIN)
    seller = make_user(db, Role.PARTS_PROVIDER)
    other = make_user(db, Role.PARTS_PROVIDER)
    mine = Listing(seller_id=seller.id, type=ListingType.PART, status=ListingStatus.LIVE,
                   title="Brake pads", price_minor=1_000_00)  # fmt: skip
    theirs = Listing(seller_id=other.id, type=ListingType.PART, status=ListingStatus.LIVE,
                     title="Oil filter", price_minor=500_00)  # fmt: skip
    db.add_all([mine, theirs])
    db.commit()

    page = client.get(f"{API}/admin/listings", params={"seller_id": str(seller.id)},
                      headers=auth_headers(admin)).json()  # fmt: skip
    assert [i["title"] for i in page["items"]] == ["Brake pads"]

    down = client.post(f"{API}/admin/listings/{mine.id}/suspend", json={"reason": "Check photos"},
                       headers=auth_headers(admin))  # fmt: skip
    assert down.json()["status"] == "suspended"
    back = client.post(f"{API}/admin/listings/{mine.id}/reinstate", headers=auth_headers(admin))
    assert back.status_code == 200 and back.json()["status"] == "live"
    again = client.post(f"{API}/admin/listings/{mine.id}/reinstate", headers=auth_headers(admin))
    assert again.status_code == 404


def test_admin_sees_one_listing_in_any_status(client, db):
    from app.modules.catalog.models import Listing, ListingStatus, ListingType

    admin = make_user(db, Role.ADMIN)
    seller = make_user(db, Role.DEALER)
    listing = Listing(seller_id=seller.id, type=ListingType.VEHICLE, status=ListingStatus.PENDING,
                      title="2015 Camry", price_minor=9_000_000_00)  # fmt: skip
    db.add(listing)
    db.commit()
    r = client.get(f"{API}/admin/listings/{listing.id}", headers=auth_headers(admin))
    assert r.status_code == 200 and r.json()["status"] == "pending"
    assert (
        client.get(f"{API}/admin/listings/{listing.id}", headers=auth_headers(seller)).status_code
        == 403
    )


def test_admin_changes_and_removes_a_business_logo(client, db):
    from app.core.audit import AuditLog
    from tests.test_profile_pictures import PNG

    admin = make_user(db, Role.ADMIN)
    garage = make_user(db, Role.MECHANIC, business_name="Wuse Auto Clinic")
    url = f"{API}/admin/users/{garage.id}/logo"

    put = client.put(
        url, headers=auth_headers(admin), files={"file": ("logo.png", PNG, "image/png")}
    )
    assert put.status_code == 200, put.text
    assert put.json()["logo_url"] and put.json()["photo_url"]  # the apps show it straight away
    db.refresh(garage)
    assert garage.logo_key
    assert (
        db.query(AuditLog).filter_by(action="Changed business logo", target=garage.ref).count() == 1
    )

    bad = client.put(
        url, headers=auth_headers(admin), files={"file": ("x.pdf", b"%PDF-1.7", "application/pdf")}
    )
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_file_type"

    gone = client.delete(url, headers=auth_headers(admin))
    assert gone.status_code == 200 and gone.json()["logo_url"] is None
    assert (
        db.query(AuditLog).filter_by(action="Removed business logo", target=garage.ref).count() == 1
    )

    # Not staff: refused. A customer account has no logo to set.
    other = make_user(db, Role.MECHANIC)
    assert (
        client.put(
            url, headers=auth_headers(other), files={"file": ("l.png", PNG, "image/png")}
        ).status_code
        == 403
    )
    customer = make_user(db, Role.VEHICLE_OWNER)
    r = client.put(f"{API}/admin/users/{customer.id}/logo", headers=auth_headers(admin),
                   files={"file": ("l.png", PNG, "image/png")})  # fmt: skip
    assert r.status_code == 403 and r.json()["error"]["code"] == "not_a_business"
