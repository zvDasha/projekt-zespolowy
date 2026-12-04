import unicodedata
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.embeddings import embed_books, embed_text, embed_texts, normalize_rows
from app.models import Book, BookCopy, Reservation, Review, User

# Score weights (sum = 1.0). Tuned by hand.
W_FIELD = 0.25
W_TEXT = 0.25
W_REVIEWS = 0.25
W_QUALITY = 0.15
W_AVAILABLE = 0.1

# Ratings that count as "liked" / "disliked"; 3 is neutral and ignored.
LIKE_MIN_RATING = 4
DISLIKE_MAX_RATING = 2
# Book-to-book similarity above which we say "similar to <book> you rated 5/5".
REVIEW_REASON_THRESHOLD = 0.45

# Raw cosine similarity above which we tell the user "matches your interests".
TEXT_REASON_THRESHOLD = 0.35

# Below Noise the texts are unrelated
SIM_NOISE = 0.25
SIM_STRONG = 0.6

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
    total: int
    available: int
    avg_rating: Optional[float]
    rating_count: int
    text_similarity: float = 0.0
    review_affinity: float = 0.0          
    similar_to: Optional[tuple[str, int]] = None
    similar_to_sim: float = 0.0
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)


def _load_candidates(db: Session, user: User) -> list[Candidate]:
    copies = (
        db.query(
            BookCopy.book_id,
            func.count().label("total"),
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
            func.coalesce(copies.c.total, 0),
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
        Candidate(book=b, total=t, available=a, avg_rating=float(avg) if avg is not None else None, rating_count=n)
        for b, t, a, avg, n in rows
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

def _load_user_reviews(db: Session, user: User) -> list[Review]:
    return (
        db.query(Review)
        .options(joinedload(Review.book))
        .filter(Review.user_id == user.id)
        .all()
    )


def _review_vectors(reviews: list[Review]) -> list:
    """One vector per review: the reviewed book, shifted towards the user's comment.
    "Świetna, wciągająca fantastyka" says more about the taste than the rating alone."""
    book_vectors = embed_books({r.book_id: _book_text(r.book) for r in reviews})
    with_comment = [r for r in reviews if r.comment]
    comment_vectors = dict(zip([r.id for r in with_comment], embed_texts([r.comment for r in with_comment])))
    vectors = []
    for r in reviews:
        v = book_vectors[r.book_id]
        if r.id in comment_vectors:
            v = normalize_rows((v + comment_vectors[r.id])[None, :])[0]
        vectors.append(v)
    return vectors


def _add_review_affinity(candidates: list[Candidate], reviews: list[Review]) -> None:
    liked = [r for r in reviews if r.rating >= LIKE_MIN_RATING]
    disliked = [r for r in reviews if r.rating <= DISLIKE_MAX_RATING]
    if not candidates or not (liked or disliked):
        return

    signal_reviews = liked + disliked
    review_vectors = _review_vectors(signal_reviews)
    candidate_vectors = embed_books({c.book.id: _book_text(c.book) for c in candidates})

    for c in candidates:
        best_like, best_dislike = 0.0, 0.0
        for review, vector in zip(signal_reviews, review_vectors):
            sim = float(candidate_vectors[c.book.id] @ vector)
            fit = _similarity_to_fit(sim)
            if review.rating >= LIKE_MIN_RATING:
                strength = (review.rating - 3) / 2          # 5/5 -> 1.0, 4/5 -> 0.5
                if fit * strength > best_like:
                    best_like = fit * strength
                    c.similar_to = (review.book.title, review.rating)
                    c.similar_to_sim = sim
            else:
                strength = (3 - review.rating) / 2          # 1/5 -> 1.0, 2/5 -> 0.5
                best_dislike = max(best_dislike, fit * strength)
        c.review_affinity = best_like - best_dislike

def _similarity_to_fit(sim: float) -> float:
    return min(1.0, max(0.0, (sim - SIM_NOISE) / (SIM_STRONG - SIM_NOISE)))

def recommend(db: Session, user: User, limit: int = 10) -> tuple[list[Candidate], list[str]]:
    candidates = _load_candidates(db, user)
    field_weights = genre_weights_for_field(user.field_of_study)
    profile_text = _user_profile_text(user)
    reviews = _load_user_reviews(db, user)

    used_signals = []
    if field_weights:
        used_signals.append("field_of_study")
    if profile_text:
        used_signals.append("text_similarity")
    if any(r.rating != 3 for r in reviews):
        used_signals.append("reviews")

    _add_text_similarity(candidates, profile_text)
    _add_review_affinity(candidates, reviews)
    for c in candidates:
        field_fit = field_weights.get(normalize(c.book.genre), 0.0)
        text_fit = _similarity_to_fit(c.text_similarity) if profile_text else 0.0
        review_fit = (c.review_affinity + 1) / 2 
        c.score = (
            W_FIELD * field_fit
            + W_TEXT * text_fit
            + W_REVIEWS * review_fit
            + W_QUALITY * _quality(c)
            + W_AVAILABLE * (1.0 if c.available > 0 else 0.0)
        )
        if c.similar_to and c.similar_to_sim >= REVIEW_REASON_THRESHOLD:
            title, rating = c.similar_to
            c.reasons.append(f"Podobna do '{title}' (twoja ocena: {rating}/5)")
        if c.text_similarity >= TEXT_REASON_THRESHOLD:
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