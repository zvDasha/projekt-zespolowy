from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.recommendations import recommend
from app.schemas import RecommendationsResponse, RecommendedBook
from app.security import get_current_user

router = APIRouter(prefix="/recommendations", tags=["Recommendations"])

@router.get("", response_model=RecommendationsResponse)
def get_recommendations(
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    candidates, used_signals = recommend(db, current_user, limit)
    return RecommendationsResponse(
        used_signals=used_signals,
        items=[
            RecommendedBook(
                id=c.book.id,
                title=c.book.title,
                author=c.book.author,
                genre=c.book.genre,
                cover_url=c.book.cover_url,
                total_copies=c.total,
                available_copies=c.available,
                average_rating=round(c.avg_rating, 2) if c.avg_rating is not None else None,
                score=round(c.score, 3),
                reasons=c.reasons,
            )
            for c in candidates
        ],
    )