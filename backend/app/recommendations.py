import unicodedata
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.embeddings import embed_books, embed_text
from app.models import Book, BookCopy, Reservation, Review, User

# Score weights (sum = 1.0). Tuned by hand; later steps add more signals.
W_FIELD = 0.35
W_TEXT = 0.35
W_QUALITY = 0.2
W_AVAILABLE = 0.1

# Raw cosine similarity above which we tell the user "matches your interests".
TEXT_REASON_THRESHOLD = 0.35

# Bayesian average: a book with a single 5/5 should not beat one with twenty 4.5/5.
PRIOR_RATING = 3.0
PRIOR_WEIGHT = 2

# Field of study (word stem, no Polish letters) -> genre (normalized) -> how well it fits (0..1).
# Stems match variants: "Informatyka", "informatyka stosowana", "Inżynieria i informatyka"...
FIELD_GENRE_WEIGHTS: dict[str, dict[str, float]] = {
    "informaty": {"informatyka": 1.0, "fantastyka": 0.4},
    "matematy": {"informatyka": 0.7, "fantastyka": 0.3},
    "fizy": {"fantastyka": 0.6, "informatyka": 0.5},
    "astronom": {"fantastyka": 0.8, "informatyka": 0.3},
    "psycholog": {"psychologia": 1.0, "rozwoj osobisty": 0.6},
    "pedagog": {"psychologia": 0.8, "rozwoj osobisty": 0.5},
    "socjolog": {"psychologia": 0.7, "klasyka": 0.4},
    "filolog": {"klasyka": 1.0, "fantastyka": 0.4},
    "polonisty": {"klasyka": 1.0},
    "histor": {"klasyka": 0.8},
    "filozof": {"klasyka": 0.8, "psychologia": 0.5},
    "zarzadz": {"rozwoj osobisty": 0.9, "psychologia": 0.5},
    "ekonom": {"rozwoj osobisty": 0.7, "psychologia": 0.4},
    "finans": {"rozwoj osobisty": 0.7},
}


def normalize(text: Optional[str]) -> str:
    if not text:
        return ""
    text = text.lower().replace("ł", "l")
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).strip()


def genre_weights_for_field(field_of_study: Optional[str]) -> dict[str, float]:
    field_norm = normalize(field_of_study)
    weights: dict[str, float] = {}
    for stem, genres in FIELD_GENRE_WEIGHTS.items():
        if stem in field_norm:
            for genre, weight in genres.items():
                weights[genre] = max(weights.get(genre, 0.0), weight)
    return weights


@dataclass
class Candidate:
    book: Book
    available: int
    avg_rating: Optional[float]
    rating_count: int
    text_similarity: float = 0.0
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)


def _load_candidates(db: Session, user: User) -> list[Candidate]:
    copies = (
        db.query(
            BookCopy.book_id,
            func.count().filter(BookCopy.status == "available").label("available"),
        )
        .group_by(BookCopy.book_id)
        .subquery()
    )
    ratings = (
        db.query(
            Review.book_id,
            func.avg(Review.rating).label("avg"),
            func.count().label("cnt"),
        )
        .group_by(Review.book_id)
        .subquery()
    )
    # books the user already borrowed/reserved or reviewed are not recommended again
    seen = (
        db.query(BookCopy.book_id)
        .join(Reservation, Reservation.book_copy_id == BookCopy.id)
        .filter(Reservation.user_id == user.id, Reservation.status != "cancelled")
        .union(db.query(Review.book_id).filter(Review.user_id == user.id))
    )
    rows = (
        db.query(
            Book,
            func.coalesce(copies.c.available, 0),
            ratings.c.avg,
            func.coalesce(ratings.c.cnt, 0),
        )
        .outerjoin(copies, copies.c.book_id == Book.id)
        .outerjoin(ratings, ratings.c.book_id == Book.id)
        .filter(Book.id.not_in(seen))
        .all()
    )
    return [
        Candidate(book=b, available=a, avg_rating=float(avg) if avg is not None else None, rating_count=n)
        for b, a, avg, n in rows
    ]

# Bayesian average
def _quality(c: Candidate) -> float:
    total = (c.avg_rating or 0) * c.rating_count + PRIOR_RATING * PRIOR_WEIGHT
    return total / (c.rating_count + PRIOR_WEIGHT) / 5


def _user_profile_text(user: User) -> str:
    parts = []
    if user.field_of_study:
        parts.append(f"Kierunek studiów: {user.field_of_study}.")
    if user.preferences_text:
        parts.append(f"Zainteresowania: {user.preferences_text}")
    return " ".join(parts)


def _book_text(book: Book) -> str:
    return f"{book.title}. {book.genre}. {book.description or ''}".strip()


def _add_text_similarity(candidates: list[Candidate], profile_text: str) -> None:
    if not profile_text or not candidates:
        return
    book_vectors = embed_books({c.book.id: _book_text(c.book) for c in candidates})
    user_vector = embed_text(profile_text)
    for c in candidates:
        # both vectors have length 1, so the dot product = cosine similarity
        c.text_similarity = float(book_vectors[c.book.id] @ user_vector)

# Min-max scaling
def _scale_to_unit(values: list[float]) -> list[float]:
    low, high = min(values), max(values)
    if high - low < 1e-6:
        return [0.0 for _ in values]
    return [(v - low) / (high - low) for v in values]


def recommend(db: Session, user: User, limit: int = 10) -> tuple[list[Candidate], list[str]]:
    candidates = _load_candidates(db, user)
    field_weights = genre_weights_for_field(user.field_of_study)
    profile_text = _user_profile_text(user)

    used_signals = []
    if field_weights:
        used_signals.append("field_of_study")
    if profile_text:
        used_signals.append("text_similarity")

    _add_text_similarity(candidates, profile_text)
    text_fits = _scale_to_unit([c.text_similarity for c in candidates]) if candidates else []

    for c, text_fit in zip(candidates, text_fits):
        field_fit = field_weights.get(normalize(c.book.genre), 0.0)
        c.score = (
            W_FIELD * field_fit
            + W_TEXT * text_fit
            + W_QUALITY * _quality(c)
            + W_AVAILABLE * (1.0 if c.available > 0 else 0.0)
        )
        if c.text_similarity >= TEXT_REASON_THRESHOLD and text_fit >= 0.5:
            c.reasons.append("Pasuje do Twoich zainteresowań")
        if field_fit >= 0.5:
            c.reasons.append(f"Pasuje do kierunku: {user.field_of_study}")
        elif field_fit > 0:
            c.reasons.append(f"Może zainteresować studentów kierunku: {user.field_of_study}")
        if c.avg_rating is not None and c.avg_rating >= 4:
            c.reasons.append(f"Wysoko oceniana ({c.avg_rating:.1f}/5)")
        if c.available > 0:
            c.reasons.append("Dostępna od ręki")
        if not c.reasons:
            c.reasons.append("Popularna w bibliotece")

    candidates.sort(key=lambda c: (c.score, c.rating_count), reverse=True)
    return candidates[:limit], used_signals