from app.models import BookCopy, Reservation, User
from app.recommendations import genre_weights_for_field
from app.security import create_access_token


def make_reader(db, field_of_study=None):
    user = User(email=f"rec{id(object())}@test.pl", full_name="R", role="reader",
                field_of_study=field_of_study)
    db.add(user)
    db.flush()
    return user, {"Authorization": f"Bearer {create_access_token(user.id, user.role)}"}


def titles(response):
    assert response.status_code == 200, response.text
    return [b["title"] for b in response.json()["items"]]


def test_field_matching_handles_variants():
    assert genre_weights_for_field("Informatyka stosowana")["informatyka"] == 1.0
    assert genre_weights_for_field("PSYCHOLOGIA")["rozwoj osobisty"] == 0.6
    assert genre_weights_for_field("Weterynaria") == {}


def test_field_of_study_drives_ranking(client, db, make_book):
    make_book("Lalka", genre="Klasyka", copies=1)
    make_book("Clean Code", genre="Informatyka", copies=1)
    make_book("Pułapki myślenia", genre="Psychologia", copies=1)
    _, headers = make_reader(db, "Informatyka")

    r = client.get("/recommendations", headers=headers)
    assert titles(r)[0] == "Clean Code"
    assert "field_of_study" in r.json()["used_signals"]
    assert "Pasuje do kierunku: Informatyka" in r.json()["items"][0]["reasons"]


def test_without_profile_falls_back_to_ratings(client, db, make_book):
    make_book("Średnia", ratings=(3, 3), copies=1)
    make_book("Świetna", ratings=(5, 5, 4), copies=1)
    _, headers = make_reader(db)

    r = client.get("/recommendations", headers=headers)
    assert titles(r)[0] == "Świetna"
    assert r.json()["used_signals"] == []


def test_already_borrowed_books_are_excluded(client, db, make_book):
    read = make_book("Przeczytana", genre="Informatyka")
    make_book("Nowa", genre="Informatyka")
    user, headers = make_reader(db, "Informatyka")
    copy = BookCopy(book_id=read.id, inventory_number="X-1", status="borrowed")
    db.add(copy)
    db.flush()
    db.add(Reservation(user_id=user.id, book_copy_id=copy.id, status="confirmed"))
    db.flush()

    assert "Przeczytana" not in titles(client.get("/recommendations", headers=headers))


def test_requires_login(client):
    assert client.get("/recommendations").status_code == 401



def test_interests_text_drives_ranking(client, db, make_book):
    make_book("Wojna i pokój", genre="Powieść", description="Historia, wojna i losy rodzin.", copies=1)
    make_book("Solaris", genre="Powieść", description="Kontakt z obcą inteligencją na odległej planeta.", copies=1)
    user, headers = make_reader(db)
    user.preferences_text = "Lubię kosmos i science-fiction"
    db.flush()

    r = client.get("/recommendations", headers=headers)
    assert titles(r)[0] == "Solaris"
    assert "text_similarity" in r.json()["used_signals"]
    assert "Pasuje do Twoich zainteresowań" in r.json()["items"][0]["reasons"]


def test_unmapped_field_still_matches_by_meaning(client, db, make_book):
    make_book("Kod doskonały", genre="Informatyka", description="Programowanie i algorytmy.", copies=1)
    make_book("Psy i koty", genre="Poradnik", description="Jak dbać o zwierzęta.", copies=1)
    _, headers = make_reader(db, "Weterynaria")

    assert titles(client.get("/recommendations", headers=headers))[0] == "Psy i koty"


def test_no_profile_means_no_model_call(client, db, make_book, fake_embedder):
    make_book("Cokolwiek", copies=1)
    _, headers = make_reader(db)
    client.get("/recommendations", headers=headers)
    assert fake_embedder.calls == 0


# ---------- step 3: the user's own reviews ----------

def add_my_review(db, user, book, rating, comment=None):
    """A review needs a confirmed reservation of the same user (DB trigger)."""
    from app.models import Review
    copy = BookCopy(book_id=book.id, inventory_number=f"MY-{book.id}-{user.id}", status="borrowed")
    db.add(copy)
    db.flush()
    reservation = Reservation(user_id=user.id, book_copy_id=copy.id, status="confirmed")
    db.add(reservation)
    db.flush()
    db.add(Review(user_id=user.id, book_id=book.id, reservation_id=reservation.id,
                  rating=rating, comment=comment))
    db.flush()


def test_liked_book_pulls_similar_books_up(client, db, make_book):
    loved = make_book("Kosmiczna odyseja", genre="Powieść", description="Podróż w kosmos.")
    make_book("Wojna i pokój", genre="Powieść", description="Historia i wojna.", copies=1)
    make_book("Solaris", genre="Powieść", description="Obca planeta.", copies=1)
    user, headers = make_reader(db)
    add_my_review(db, user, loved, 5)

    r = client.get("/recommendations", headers=headers)
    assert titles(r)[0] == "Solaris"
    assert "reviews" in r.json()["used_signals"]
    assert "Podobna do 'Kosmiczna odyseja' (twoja ocena: 5/5)" in r.json()["items"][0]["reasons"]


def test_disliked_book_pushes_similar_books_down(client, db, make_book):
    hated = make_book("Średniowiecze", genre="Powieść", description="Historia i wojna.")
    make_book("Bitwa", genre="Powieść", description="Wojna.", copies=1)
    make_book("Psy i koty", genre="Powieść", description="Zwierzęta.", copies=1)
    user, headers = make_reader(db)
    add_my_review(db, user, hated, 1)

    assert titles(client.get("/recommendations", headers=headers)) == ["Psy i koty", "Bitwa"]


def test_review_comment_shapes_the_taste(client, db, make_book):
    # the book itself is neutral, the comment says what the reader liked about it
    read = make_book("Zbiór opowiadań", genre="Powieść", description="Różne opowiadania.")
    make_book("Wojna i pokój", genre="Powieść", description="Historia i wojna.", copies=1)
    make_book("Solaris", genre="Powieść", description="Obca planeta.", copies=1)
    user, headers = make_reader(db)
    add_my_review(db, user, read, 5, comment="Najlepsze było opowiadanie o kosmos")

    assert titles(client.get("/recommendations", headers=headers))[0] == "Solaris"